# SPDX-License-Identifier: GPL-2.0-or-later
"""Research-only ex1840 patch: a 64-bin histogram page on the Z 7II top display.

Builds the patch IN MEMORY from the user's own ex1840 01.30.00 image (see
tools/z72_firmware.py) and runs it in the Unicorn replay of z72_shoulder.py.
It never writes an update container, a package member or anything flashable:
no CRC trailer is added, no EX*.BIN name is used, and the optional image dump
goes only to an ignored directory. Nothing here has run on a camera.

The patch has three parts, all assembled here from the listing below by a
small Thumb encoder (no Nikon bytes are copied; the two displaced stock
instructions are re-encoded from their mnemonics and checked against the
image before patching):

1. Compositor entry 0x0802D198 (6 bytes) -> b.w to the cave + nop.
2. Change compare 0x0802C328 (4 bytes) -> b.w to the cave.
3. Code cave at 0x08054000 in sector 6, which must be all zero.

Trigger: snapshot bytes 0x01, 0x02, 0x03 equal 'H', 'G', 1. Stock MAIN never
writes those bytes (its packer clears the snapshot and does not map them), so
without a MAIN-side module the patched MCU runs stock code. Any other value in
those bytes, including 'H', 'G' with another page id, falls back to stock.

Histogram page: the stock status screen is composed first, then only rows
0..25 (the top band: shutter/aperture digits and their L/X markers) are cleared
and replaced by 64 bars, 2 px wide, with a baseline on row 25. Rows 26..95 stay
pixel-identical to stock, so the battery, exposure, ISO, release-mode,
shots-remaining and card-message areas stay visible. Bins are 4-bit, packed
two per byte (high nibble first) in the 32 always-zero spare bytes BIN_BYTES;
bar height is v + v // 2 pixels (0..22).

Compare: when the signature is present in the current or the previous state,
bytes 0x00..0x6F are compared, so a bin, page or signature change redraws.
Otherwise the stock compare runs unchanged.
"""
import hashlib
import random
import re
import struct

import z72_shoulder as zs

CAVE, CAVE_END = 0x08054000, 0x08060000          # sector 6 tail; sector 7 stays stock
COMPOSITOR, COMPOSITOR_RESUME = 0x0802D198, 0x0802D19E
COMPARE, COMPARE_RESUME = 0x0802C328, 0x0802C32C
COMPOSITOR_LITERAL, COMPARE_LITERAL = 0x0802D270, 0x0802C34C
SIGNATURE = (0x48, 0x47)          # 'H', 'G'
HISTOGRAM_PAGE = 1
SIGNATURE_BYTES = (0x01, 0x02, 0x03)
# MAIN's packer leaves these 44 snapshot bytes zero (histogram plan, section 2).
SPARE_BYTES = tuple([0x01, 0x02, 0x03, 0x07, 0x09, 0x0B, 0x15, 0x16, 0x17, 0x23]
                    + list(range(0x26, 0x2C)) + list(range(0x33, 0x38))
                    + list(range(0x3B, 0x40)) + list(range(0x42, 0x48))
                    + list(range(0x53, 0x58)) + list(range(0x5F, 0x64)) + [0x6E, 0x6F])
BIN_BYTES = tuple(list(range(0x26, 0x2C)) + list(range(0x33, 0x38)) + list(range(0x3B, 0x40))
                  + list(range(0x42, 0x48)) + list(range(0x53, 0x58)) + list(range(0x5F, 0x64)))
FORBIDDEN = {0x04: 'MAIN copies record byte 0 here', 0x08: 'live panel setting',
             0x0A: 'panel mode selector'}
BINS, BAND_ROWS, BASELINE_ROW = 64, 26, 25
assert len(BIN_BYTES) == 32 and set(BIN_BYTES) <= set(SPARE_BYTES) and len(SPARE_BYTES) == 44


def bar_height(value):
    return value + value // 2


# --- Thumb encoder -----------------------------------------------------------
# A deliberately small, two-pass encoder for the instructions the listing uses.
# Tests cross-check its output with Capstone and, when installed, Keystone.

REGS = {'r%d' % i: i for i in range(13)}
REGS.update(sp=13, lr=14, pc=15)
CONDS = dict(eq=0, ne=1, hs=2, lo=3, mi=4, pl=5, vs=6, vc=7, hi=8, ls=9, ge=10, lt=11, gt=12, le=13)


def _reg(text, low=True):
    r = REGS.get(text.strip().lower())
    if r is None or (low and r > 7):
        raise ValueError('bad register %r' % text)
    return r


def _imm(text, bits, scale=1):
    text = text.strip()
    if not text.startswith('#'):
        raise ValueError('expected immediate, got %r' % text)
    value = int(text[1:], 0)
    if value % scale or not 0 <= value // scale < 1 << bits:
        raise ValueError('immediate out of range: %r' % text)
    return value // scale


def _reglist(text):
    mask = 0
    for part in text.strip().strip('{}').split(','):
        part = part.strip()
        if '-' in part:
            lo, hi = (_reg(p, False) for p in part.split('-'))
            mask |= sum(1 << r for r in range(lo, hi + 1))
        else:
            mask |= 1 << _reg(part, False)
    return mask


def _split(operands):
    out, depth, cur = [], 0, ''
    for ch in operands:
        if ch in '[{':
            depth += 1
        elif ch in ']}':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _branch32(source, target, link):
    offset = target - (source + 4)
    if offset & 1 or not -(1 << 24) <= offset < 1 << 24:
        raise ValueError('branch out of range')
    s = (offset >> 24) & 1
    j1 = (~((offset >> 23) & 1) ^ s) & 1
    j2 = (~((offset >> 22) & 1) ^ s) & 1
    hw1 = 0xF000 | s << 10 | (offset >> 12) & 0x3FF
    hw2 = (0xD000 if link else 0x9000) | j1 << 13 | j2 << 11 | (offset >> 1) & 0x7FF
    return struct.pack('<HH', hw1, hw2)


def _size(mnemonic, operands):
    if mnemonic in ('bl', 'b.w', 'push.w'):
        return 4
    if mnemonic == '.word':
        return 4 * len(_split(operands))
    if mnemonic == '.byte':
        return len(_split(operands))
    return 2


def _encode(m, ops, pc, symbol):
    """Encode one instruction at address pc; symbol(name) resolves labels."""
    o = _split(ops)
    lo = lambda i: _reg(o[i])

    def h(v):
        return struct.pack('<H', v)

    if m == '.word':
        return b''.join(struct.pack('<I', symbol(x)) for x in o)
    if m == '.byte':
        return bytes(int(x, 0) for x in o)
    if m == 'nop':
        return h(0xBF00)
    if m == 'bx':
        return h(0x4700 | _reg(o[0], False) << 3)
    if m in ('push', 'pop'):
        mask = _reglist(ops)
        extra = 1 << (14 if m == 'push' else 15)
        if mask & ~(0xFF | extra):
            raise ValueError('%s list not encodable in 16 bits' % m)
        return h((0xB400 if m == 'push' else 0xBC00) | bool(mask & extra) << 8 | mask & 0xFF)
    if m == 'push.w':
        mask = _reglist(ops)
        if mask & 0xA000 or bin(mask).count('1') < 2:
            raise ValueError('bad push.w list')
        return h(0xE92D) + h(mask)
    if m in ('bl', 'b.w'):
        return _branch32(pc, symbol(o[0]), m == 'bl')
    if m == 'b':
        offset = symbol(o[0]) - (pc + 4)
        if not -2048 <= offset < 2048:
            raise ValueError('b out of range')
        return h(0xE000 | (offset >> 1) & 0x7FF)
    if m[0] == 'b' and m[1:] in CONDS:
        offset = symbol(o[0]) - (pc + 4)
        if not -256 <= offset < 256:
            raise ValueError('%s out of range' % m)
        return h(0xD000 | CONDS[m[1:]] << 8 | (offset >> 1) & 0xFF)
    if m in ('ldr', 'adr'):
        target = symbol(o[1])
        base = (pc + 4) & ~3
        if target & 3 or not 0 <= target - base < 1024:
            raise ValueError('%s target not reachable: %s' % (m, o[1]))
        return h((0x4800 if m == 'ldr' else 0xA000) | lo(0) << 8 | (target - base) >> 2)
    if m == 'mov':
        d, s = _reg(o[0], False), _reg(o[1], False)
        return h(0x4600 | (d >> 3) << 7 | s << 3 | d & 7)
    if m in ('movs', 'cmp', 'adds', 'subs') and len(o) == 2 and o[1].startswith('#'):
        base = dict(movs=0x2000, cmp=0x2800, adds=0x3000, subs=0x3800)[m]
        return h(base | lo(0) << 8 | _imm(o[1], 8))
    if m == 'cmp':
        return h(0x4280 | lo(1) << 3 | lo(0))
    if m in ('adds', 'subs') and len(o) == 3:
        if o[2].startswith('#'):
            return h((0x1C00 if m == 'adds' else 0x1E00) | _imm(o[2], 3) << 6 | lo(1) << 3 | lo(0))
        return h((0x1800 if m == 'adds' else 0x1A00) | lo(2) << 6 | lo(1) << 3 | lo(0))
    if m in ('lsls', 'lsrs') and len(o) == 3:
        return h((0x0000 if m == 'lsls' else 0x0800) | _imm(o[2], 5) << 6 | lo(1) << 3 | lo(0))
    alu = dict(ands=0x4000, eors=0x4040, lsls=0x4080, lsrs=0x40C0, orrs=0x4300, bics=0x4380)
    if m in alu and len(o) == 2:
        return h(alu[m] | lo(1) << 3 | lo(0))
    if m in ('ldrb', 'strb'):
        mem = re.fullmatch(r'\[\s*(\w+)\s*,\s*(#?\w+)\s*\]', o[1])
        if not mem:
            raise ValueError('bad address %r' % o[1])
        rn, off = _reg(mem.group(1)), mem.group(2)
        if off.startswith('#'):
            return h((0x7800 if m == 'ldrb' else 0x7000) | _imm(off, 5) << 6 | rn << 3 | lo(0))
        return h((0x5C00 if m == 'ldrb' else 0x5400) | _reg(off) << 6 | rn << 3 | lo(0))
    raise ValueError('unsupported instruction: %s %s' % (m, ops))


def assemble(listing, origin):
    """Assemble listing at origin. Returns (code, labels). Supports labels,
    '@' comments, .balign N, .word and .byte; numeric branch targets are
    absolute addresses."""
    items, labels, pc = [], {}, origin
    for number, raw in enumerate(listing.splitlines(), 1):
        text = raw.split('@', 1)[0].strip()
        while ':' in text and re.match(r'^\w+:', text):
            name, text = text.split(':', 1)
            if name in labels:
                raise ValueError('duplicate label %s' % name)
            labels[name] = pc
            text = text.strip()
        if not text:
            continue
        mnemonic, _, operands = text.partition(' ')
        mnemonic = mnemonic.lower()
        if mnemonic == '.balign':
            pad = -pc % int(operands, 0)
            if pc & 1:
                raise ValueError('line %d: odd address' % number)
            items.append((pc, '.pad', pad, number))
            pc += pad
            continue
        if pc & 1:
            raise ValueError('line %d: odd address' % number)
        items.append((pc, mnemonic, operands.strip(), number))
        pc += _size(mnemonic, operands)

    def symbol(name):
        name = name.strip()
        if name in labels:
            return labels[name]
        try:
            return int(name, 0)
        except ValueError:
            raise ValueError('unknown symbol %r' % name) from None

    code = bytearray()
    for address, mnemonic, operands, number in items:
        if mnemonic == '.pad':
            code += b'\0\xbf' * (operands // 2)    # nop padding, as GNU as/Keystone
            continue
        try:
            data = _encode(mnemonic, operands, address, symbol)
        except ValueError as error:
            raise ValueError('line %d: %s' % (number, error)) from None
        if len(data) != _size(mnemonic, operands):
            raise AssertionError('size mismatch at line %d' % number)
        code += data
    return bytes(code), labels


def _signature_check(reg, hit, miss):
    """Branch to hit when [reg+1..3] = 'H','G',page; fall to miss otherwise."""
    return '\n'.join([
        '    ldrb r2, [%s, #1]' % reg, '    cmp r2, #0x%02x' % SIGNATURE[0], '    bne %s' % miss,
        '    ldrb r2, [%s, #2]' % reg, '    cmp r2, #0x%02x' % SIGNATURE[1], '    bne %s' % miss,
        '    ldrb r2, [%s, #3]' % reg, '    cmp r2, #%d' % HISTOGRAM_PAGE, '    beq %s' % hit,
        '%s:' % miss])


def cave_listing():
    """The whole cave, as assembly source. Our own code; see module docstring."""
    rows_cleared = BASELINE_ROW * 16
    return '\n'.join([
        '@ compositor hook: r0 = framebuffer, r1 = published 0x72-byte state',
        'hist_compositor:',
        _signature_check('r1', 'hist_page', 'stock_compositor_far'),
        '    b stock_compositor',
        'hist_page:',
        '    push {r4, r5, r6, r7, lr}',
        '    mov r4, r0',
        '    mov r5, r1',
        '    bl stock_compositor          @ stock status screen first',
        '    movs r0, #0',
        '    movs r1, #0',
        '    movs r2, #%d' % (rows_cleared // 2),
        '    lsls r2, r2, #1               @ %d bytes = rows 0..%d' % (rows_cleared, BASELINE_ROW - 1),
        'clear:',
        '    strb r0, [r4, r1]',
        '    adds r1, #1',
        '    cmp r1, r2',
        '    blo clear',
        '    movs r0, #0xff',
        '    adds r2, #16                  @ row %d is the baseline' % BASELINE_ROW,
        'baseline:',
        '    strb r0, [r4, r1]',
        '    adds r1, #1',
        '    cmp r1, r2',
        '    blo baseline',
        '    movs r1, #%d' % ((BASELINE_ROW - 1) * 8),
        '    lsls r1, r1, #1               @ r4 = start of row %d' % (BASELINE_ROW - 1),
        '    adds r4, r4, r1',
        '    adr r6, bin_offsets',
        '    movs r7, #0                   @ j = packed byte index 0..31',
        'bins:',
        '    ldrb r0, [r6, r7]',
        '    ldrb r0, [r5, r0]',
        '    lsrs r3, r0, #4               @ high nibble = bin 2j',
        '    movs r1, #1',
        '    ands r1, r7',
        '    lsls r1, r1, #2',
        '    movs r2, #0xc0',
        '    lsrs r2, r1                   @ mask for columns 4j, 4j+1',
        '    bl bar',
        '    ldrb r0, [r6, r7]',
        '    ldrb r0, [r5, r0]',
        '    movs r3, #15',
        '    ands r3, r0                   @ low nibble = bin 2j+1',
        '    lsrs r2, r2, #2               @ mask for columns 4j+2, 4j+3',
        '    bl bar',
        '    adds r7, #1',
        '    cmp r7, #32',
        '    blo bins',
        '    pop {r4, r5, r6, r7, pc}',
        'bar:                              @ r3 value, r2 mask, r7 j, r4 row 24',
        '    lsrs r1, r3, #1',
        '    adds r3, r3, r1               @ height = v + v/2',
        '    beq bar_done',
        '    lsrs r1, r7, #1',
        '    adds r1, r1, r4',
        'bar_row:',
        '    ldrb r0, [r1, #0]',
        '    orrs r0, r2',
        '    strb r0, [r1, #0]',
        '    subs r1, #16',
        '    subs r3, #1',
        '    bne bar_row',
        'bar_done:',
        '    bx lr',
        'stock_compositor:                 @ displaced stock prologue, re-encoded',
        '    push.w {r4, r5, r6, r7, r8, lr}',
        '    ldr r6, compositor_objects',
        '    b.w 0x%08x' % COMPOSITOR_RESUME,
        '',
        '@ compare hook: r0 = current state, r1 = previous state; 0 = changed',
        'hist_compare:',
        _signature_check('r0', 'compare_all', 'previous_check'),
        _signature_check('r1', 'compare_all', 'stock_compare'),
        '    push {r4, r5, lr}             @ displaced stock prologue, re-encoded',
        '    ldr r5, compare_fields',
        '    b.w 0x%08x' % COMPARE_RESUME,
        'compare_all:',
        '    push {r4, lr}',
        '    movs r2, #0',
        'compare_byte:',
        '    ldrb r3, [r0, r2]',
        '    ldrb r4, [r1, r2]',
        '    cmp r3, r4',
        '    bne changed',
        '    adds r2, #1',
        '    cmp r2, #0x70',
        '    blo compare_byte',
        '    movs r0, #1',
        '    pop {r4, pc}',
        'changed:',
        '    movs r0, #0',
        '    pop {r4, pc}',
        '    .balign 4',
        'compositor_objects:',
        '    .word 0x%08x                @ renderer accessor table' % zs.OBJECT_TABLE,
        'compare_fields:',
        '    .word 0x%08x                @ 65 validated field offsets' % zs.FIELD_OFFSETS,
        'bin_offsets:',
        '    .byte ' + ', '.join('0x%02x' % b for b in BIN_BYTES),
    ])


# Stock instructions the entry patches displace; re-encoded and compared with
# the image before anything is changed.
STOCK_COMPOSITOR_PROLOGUE = 'push.w {r4, r5, r6, r7, r8, lr}\nldr r6, 0x%08x' % COMPOSITOR_LITERAL
STOCK_COMPARE_PROLOGUE = 'push {r4, r5, lr}\nldr r5, 0x%08x' % COMPARE_LITERAL


class HistogramPatch:
    """Patched ex1840 image (bytes, memory only) plus a description."""
    name = 'histogram'

    def __init__(self, stock):
        stock = zs.load_ex1840_bytes(stock)
        self.base_sha256 = hashlib.sha256(stock).hexdigest()
        word = lambda a: struct.unpack_from('<I', stock, a - zs.EX_BASE)[0]
        region = stock[CAVE - zs.EX_BASE:CAVE_END - zs.EX_BASE]
        if any(region):
            raise ValueError('Code cave 0x%08X-0x%08X is not all zero' % (CAVE, CAVE_END - 1))
        if word(COMPOSITOR_LITERAL) != zs.OBJECT_TABLE or word(COMPARE_LITERAL) != zs.FIELD_OFFSETS:
            raise ValueError('Unexpected literal behind a hooked prologue')
        for site, source in ((COMPOSITOR, STOCK_COMPOSITOR_PROLOGUE), (COMPARE, STOCK_COMPARE_PROLOGUE)):
            expected = assemble(source, site)[0]
            if stock[site - zs.EX_BASE:site - zs.EX_BASE + len(expected)] != expected:
                raise ValueError('Unexpected instructions at 0x%08X' % site)
        self.listing = cave_listing()
        self.cave, self.labels = assemble(self.listing, CAVE)
        if CAVE + len(self.cave) > CAVE_END:
            raise ValueError('Cave code does not fit')
        hook_compositor = assemble('b.w 0x%08x\nnop' % self.labels['hist_compositor'], COMPOSITOR)[0]
        hook_compare = assemble('b.w 0x%08x' % self.labels['hist_compare'], COMPARE)[0]
        image = bytearray(stock)
        self.changes = []
        for address, data in ((COMPOSITOR, hook_compositor), (COMPARE, hook_compare), (CAVE, self.cave)):
            image[address - zs.EX_BASE:address - zs.EX_BASE + len(data)] = data
            self.changes.append(dict(address='0x%08x' % address, length=len(data)))
        self.image = bytes(image)
        self.sha256 = hashlib.sha256(self.image).hexdigest()

    def changes_outside(self, stock):
        """Addresses that differ from stock outside the three written regions."""
        written = set()
        for change in self.changes:
            start = int(change['address'], 16) - zs.EX_BASE
            written.update(range(start, start + change['length']))
        return [zs.EX_BASE + i for i, (a, b) in enumerate(zip(stock, self.image))
                if a != b and i not in written]

    def evidence(self):
        return dict(patch=self.name, research_only=True, flashable_container_written=False,
                    base_image_sha256=self.base_sha256, patched_image_sha256=self.sha256,
                    cave='0x%08x' % CAVE, cave_bytes=len(self.cave), changes=self.changes,
                    trigger="bytes 0x01-0x03 = 'H','G',%d" % HISTOGRAM_PAGE,
                    histogram_rows='0-%d replaced; %d-95 stock' % (BASELINE_ROW, BAND_ROWS),
                    bins=BINS, bin_bytes=['0x%02x' % b for b in BIN_BYTES])


# --- histogram payloads and the independent reference ------------------------

def pack_bins(bins):
    bins = list(bins)
    if len(bins) != BINS or any(not 0 <= v <= 15 for v in bins):
        raise ValueError('Expected 64 bins of 0..15')
    return {offset: bins[2 * j] << 4 | bins[2 * j + 1] for j, offset in enumerate(BIN_BYTES)}


def unpack_bins(payload):
    out = []
    for offset in BIN_BYTES:
        out += [payload[offset] >> 4, payload[offset] & 15]
    return out


def has_signature(payload):
    return tuple(payload[1:4]) == SIGNATURE + (HISTOGRAM_PAGE,)


def with_histogram(payload, bins, page=HISTOGRAM_PAGE):
    data = bytearray(payload)
    data[1:4] = bytes(SIGNATURE + (page,))
    for offset, value in pack_bins(bins).items():
        data[offset] = value
    return bytes(data)


def reference_page(stock_fb, payload):
    """Histogram page drawn independently, pixel by pixel, over a stock frame."""
    fb = bytearray(stock_fb)

    def put(x, y, lit):
        bit = 0x80 >> (x % 8)
        fb[y * 16 + x // 8] = fb[y * 16 + x // 8] | bit if lit else fb[y * 16 + x // 8] & ~bit
    for y in range(BAND_ROWS):
        for x in range(zs.WIDTH):
            put(x, y, y == BASELINE_ROW)
    for i, value in enumerate(unpack_bins(payload)):
        for y in range(BASELINE_ROW - bar_height(value), BASELINE_ROW):
            put(2 * i, y, True)
            put(2 * i + 1, y, True)
    return bytes(fb)


def shaped_bins(center, width, peak=15, floor=0):
    """A smooth one-peak histogram (demo and test data, not image statistics)."""
    out = []
    for i in range(BINS):
        d = (i - center) / max(width, 1)
        out.append(max(floor, min(15, int(round(peak / (1 + d * d))))))
    return out


# --- M4a equivalence ---------------------------------------------------------

def random_valid_payload(rng, fields):
    """A random state inside the validator ranges (fields: offset -> values)."""
    p = bytearray(112)
    for offset, values in fields.items():
        p[offset] = rng.choice(values)
    p[0x0A] = 0      # handler mode 0, the compose path
    return p


def noisy_spare(rng, payload):
    """Random non-zero values in every spare byte; never the full signature."""
    p = bytearray(payload)
    for offset in SPARE_BYTES:
        p[offset] = rng.randrange(1, 256)
    while has_signature(p):
        p[3] = rng.randrange(1, 256)
    return p


def equivalence_states(fields, count=300, seed=0x4D34):
    """M4a matrix: byte 4 = 0..255 plus random states, spare bytes all random
    non-zero, signature absent; includes repeats and spare-only changes."""
    rng = random.Random(seed)
    states = []
    for byte4 in range(256):
        p = noisy_spare(rng, random_valid_payload(rng, fields))
        p[4] = byte4
        states.append(bytes(p))
        if byte4 % 32 == 0:
            states.append(bytes(p))                      # exact repeat
            states.append(bytes(noisy_spare(rng, p)))     # spare-only change
    while len(states) < max(count, 300):
        p = noisy_spare(rng, random_valid_payload(rng, fields))
        p[4], p[6], p[0x41] = rng.randrange(256), rng.randrange(256), rng.randrange(256)
        states.append(bytes(p))
    return states


def run_pair(stock, patched, payload):
    """Feed one payload to both renderers; returns (stock_result, patched_result).
    A Unicorn fault is returned as {'fault': text} so both sides can be compared."""
    out = []
    for renderer in (stock, patched):
        try:
            out.append(renderer.handle(payload))
        except Exception as error:       # UcError from replayed stock code
            out.append(dict(fault=type(error).__name__ + ': ' + str(error)))
    return out


COMPARED_KEYS = ('fb', 'validator_return', 'validator_ok', 'failed_field', 'mode',
                 'compare_equal', 'redraw', 'composes', 'flushes', 'mcu_errors', 'alias_reads',
                 'fault')


def equivalence(stock_image, states, patch=None, flash_alias=True):
    """Trigger-off check: patched output equals stock for every state.

    A state where both sides fault is not a comparison of outputs, so it is
    counted in stock_faults and left out of states_compared. With the default
    flash alias at 0 no state is expected to fault; alias_read_states counts
    the states whose stock run read the alias (NULL glyph descriptor)."""
    patch = patch or HistogramPatch(stock_image)
    stock = zs.Ex1840Renderer(stock_image, flash_alias=flash_alias)
    patched = zs.Ex1840Renderer(stock_image, patch=patch, flash_alias=flash_alias)
    mismatches, faults, redraws, alias_states = [], 0, 0, 0
    for number, payload in enumerate(states):
        if has_signature(payload):
            raise ValueError('equivalence state %d carries the signature' % number)
        a, b = run_pair(stock, patched, payload)
        faults += 'fault' in a
        alias_states += bool(a.get('alias_reads'))
        redraws += bool(a.get('redraw'))
        if any(a.get(k) != b.get(k) for k in COMPARED_KEYS):
            mismatches.append(number)
    return dict(states=len(states), states_compared=len(states) - faults,
                mismatches=mismatches, stock_faults=faults, alias_read_states=alias_states,
                stock_redraws=redraws, byte4_values=len({s[4] for s in states}),
                spare_bytes_nonzero=all(all(s[o] for o in SPARE_BYTES) for s in states),
                patched_image_sha256=patch.sha256)


def histogram_check(stock_image, fields, count=40, seed=0x4849, patch=None):
    """Signature-on check: each page equals reference_page(stock frame) and the
    rows below the band equal stock; bin-only changes redraw."""
    patch = patch or HistogramPatch(stock_image)
    rng = random.Random(seed)
    stock = zs.Ex1840Renderer(stock_image)
    patched = zs.Ex1840Renderer(stock_image, patch=patch)
    band = BAND_ROWS * 16
    report = dict(pages=0, reference_mismatches=[], status_rows_mismatches=[], missed_redraws=[],
                  validator_failures=0, faults=0)
    base = None
    for number in range(count):
        if number % 4 == 0 or base is None:
            base = bytes(random_valid_payload(rng, fields))
            for o in (0x5B, 0x5C, 0x5D):     # avoid the NULL glyph-descriptor combination
                if base[o] in (11, 12):
                    base = base[:o] + b'\xff' + base[o + 1:]
        bins = [rng.randrange(16) for _ in range(BINS)]
        payload = with_histogram(base, bins)
        a, b = run_pair(stock, patched, payload)
        if 'fault' in a or 'fault' in b:
            report['faults'] += 1
            continue
        report['pages'] += 1
        report['validator_failures'] += not b['validator_ok']
        if not b['redraw']:
            report['missed_redraws'].append(number)
        stock_fb = stock_frame(stock_image, payload)
        if b['fb'] != reference_page(stock_fb, payload):
            report['reference_mismatches'].append(number)
        if b['fb'][band:] != stock_fb[band:]:
            report['status_rows_mismatches'].append(number)
    return report


_STOCK_CACHE = {}


def stock_frame(stock_image, payload):
    """Stock compose of payload from a fresh stock renderer (no carried state)."""
    key = hashlib.sha256(stock_image).hexdigest()
    if key not in _STOCK_CACHE:
        _STOCK_CACHE[key] = zs.Ex1840Renderer(stock_image)
    r = _STOCK_CACHE[key]
    r.uc.mem_write(zs.PUBLISHED_STATE, bytes(payload) + struct.pack('<H', len(payload)))
    r.call(zs.CLEAR_COMPOSE, zs.NATIVE_FB, zs.PUBLISHED_STATE)
    return bytes(r.uc.mem_read(zs.NATIVE_FB, zs.FB_SIZE))
