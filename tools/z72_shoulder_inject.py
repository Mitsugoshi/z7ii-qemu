# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic Z 7II top-display frames: build valid channel-8 tag-4 frames from
a readable description, for offline rendering with z72_shoulder.py.

FIELDS lists the 65 offsets ex1840 01.30.00 validates (table 0x2000E940) and
the values each checker (table 0x2000EA88) accepts. The ranges were found by
running every checker on every byte value in Unicorn; the firmware-gated tests
re-derive them from the user's image and compare. 'area' is where a field's
pixels were seen to change on the 128x96 panel over random valid states (stock
compose); field meanings are not established.

Injection is offline only. QEMU has no ex1840 core: its EX MCU test peer only
answers MAIN's link and the observer is read-only, so nothing in QEMU consumes a
tag-4 frame. Frames built here use the capture file format (concatenated
256-byte wire frames plus a JSON summary) and go through the same --render path.

Spec (JSON): {"frames": [FRAME, ...]} or a single FRAME. FRAME keys, all optional:
  base         "blank" (digits 255, everything else 0), "zero", or "previous"
               (default: "blank" for the first frame, "previous" after)
  fields       {"0x10": 3, ...}       validated fields, range-checked
  spare        {"0x26": 17, ...}      the 44 always-zero spare bytes, any value
  unvalidated  {"0x04": 9, ...}       MAIN-written bytes the MCU does not check
  histogram    {"bins": [64 x 0..15], "page": 1}   signature + packed bins
               (needs a patched image to show; stock ex1840 ignores it)
  repeat       send this frame N times (default 1)
"""
import json
from pathlib import Path
import struct
import zlib

import z72_shoulder as zs
from z72_shoulder_patch import (BIN_BYTES, BINS, FORBIDDEN, HISTOGRAM_PAGE, SIGNATURE,
                                SIGNATURE_BYTES, SPARE_BYTES, pack_bins, shaped_bins)

DIGIT = tuple(range(10)) + (255,)
KINDS = {
    'tag': (4,), 'flag': (0, 1), 'any': tuple(range(256)), 'sel2': (0, 1, 2), 'sel3': tuple(range(4)),
    'sel4': tuple(range(5)), 'sel5': tuple(range(6)), 'sel8': tuple(range(9)), 'num9': tuple(range(10)),
    'digit': DIGIT, 'digit11': tuple(range(10)) + (11, 255), 'digit11_12': tuple(range(10)) + (11, 12, 255),
    'hex': tuple(range(16)) + (255,),
}
TOP_L, TOP_R, MID, ISO, BOT_L, BOT_R = ('top band, left', 'top band, right', 'middle row',
                                        'ISO row', 'bottom row, left', 'bottom row, right')
# offset: (kind, area)
FIELDS = {
    0x00: ('tag', 'tag byte'), 0x05: ('flag', 'whole panel'), 0x08: ('any', 'not drawn; panel setting'),
    0x0A: ('sel3', 'handler mode (0 compose, 1-3 fill/checkerboard)'),
    0x0C: ('sel4', TOP_L), 0x0D: ('sel4', TOP_L), 0x0E: ('sel4', TOP_L), 0x0F: ('sel8', TOP_L),
    0x10: ('digit', TOP_L), 0x11: ('digit', TOP_L), 0x12: ('digit', TOP_L), 0x13: ('digit11', TOP_L),
    0x14: ('flag', TOP_L), 0x18: ('sel4', TOP_R), 0x19: ('sel4', TOP_R), 0x1A: ('sel4', TOP_R),
    0x1B: ('sel4', TOP_R), 0x1C: ('sel5', TOP_R), 0x1D: ('digit11', TOP_R), 0x1E: ('digit11', TOP_R),
    0x1F: ('digit', TOP_R), 0x20: ('flag', TOP_R), 0x21: ('hex', TOP_R), 0x22: ('hex', TOP_R),
    0x24: ('sel4', MID), 0x25: ('flag', MID), 0x2C: ('sel4', MID), 0x2D: ('sel4', MID),
    0x2E: ('flag', MID), 0x2F: ('sel4', MID), 0x30: ('digit', MID), 0x31: ('digit', MID),
    0x32: ('flag', MID), 0x38: ('sel4', MID), 0x39: ('sel2', MID), 0x3A: ('sel5', MID),
    0x40: ('sel4', 'rows 27-72'), 0x48: ('sel4', ISO), 0x49: ('flag', ISO), 0x4A: ('sel4', ISO),
    0x4B: ('sel3', ISO), 0x4C: ('digit', ISO), 0x4D: ('digit', ISO), 0x4E: ('digit', ISO),
    0x4F: ('digit', ISO), 0x50: ('digit', ISO), 0x51: ('digit', ISO), 0x52: ('flag', ISO),
    0x58: ('sel4', BOT_L), 0x59: ('sel3', BOT_L), 0x5A: ('sel4', BOT_L), 0x5B: ('digit11', BOT_L),
    0x5C: ('digit11_12', BOT_L), 0x5D: ('digit11', BOT_L), 0x5E: ('any', 'not drawn'),
    0x64: ('sel4', BOT_R), 0x65: ('sel4', BOT_R), 0x66: ('num9', BOT_R), 0x67: ('digit11', BOT_R),
    0x68: ('digit', BOT_R), 0x69: ('digit', BOT_R), 0x6A: ('flag', BOT_R), 0x6B: ('flag', BOT_R),
    0x6C: ('sel3', BOT_R), 0x6D: ('flag', BOT_R),
}
UNVALIDATED = (0x04, 0x06, 0x41)    # written by MAIN, not checked by ex1840
assert len(FIELDS) == 65 and not set(FIELDS) & set(SPARE_BYTES)
assert set(range(112)) == set(FIELDS) | set(SPARE_BYTES) | set(UNVALIDATED)


def allowed(offset):
    return KINDS[FIELDS[offset][0]]


def field_values():
    """offset -> allowed values, for random state generation."""
    return {offset: allowed(offset) for offset in FIELDS}


def blank_payload():
    p = bytearray(112)
    for offset in FIELDS:
        p[offset] = 255 if 255 in allowed(offset) and len(allowed(offset)) < 256 else allowed(offset)[0]
    return bytes(p)


def _offset(key):
    value = int(key, 0) if isinstance(key, str) else key
    if not isinstance(value, int) or not 0 <= value < 112:
        raise ValueError('offset out of range: %r' % (key,))
    return value


def _byte(value, what):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 255:
        raise ValueError('%s must be an integer 0..255' % what)
    return value


def build_payload(spec, previous=None, allow_invalid=False):
    """One 112-byte tag-4 payload from a FRAME description."""
    unknown = set(spec) - {'base', 'fields', 'spare', 'unvalidated', 'histogram', 'repeat'}
    if unknown:
        raise ValueError('unknown frame keys: %s' % ', '.join(sorted(unknown)))
    base = spec.get('base', 'previous' if previous is not None else 'blank')
    if base == 'previous':
        if previous is None:
            raise ValueError('base "previous" needs a previous frame')
        p = bytearray(previous)
    elif base in ('blank', 'zero'):
        p = bytearray(blank_payload() if base == 'blank' else bytes(112))
        p[0] = 4
    else:
        raise ValueError('base must be blank, zero or previous')
    for key, value in spec.get('fields', {}).items():
        offset = _offset(key)
        if offset not in FIELDS:
            raise ValueError('0x%02x is not a validated field' % offset)
        if offset == 0:
            raise ValueError('the tag byte is fixed at 4')
        _byte(value, 'field 0x%02x' % offset)
        if value not in allowed(offset) and not allow_invalid:
            raise ValueError('field 0x%02x=%d is outside the validator range (%s)'
                             % (offset, value, FIELDS[offset][0]))
        p[offset] = value
    for key, value in spec.get('spare', {}).items():
        offset = _offset(key)
        if offset in FORBIDDEN:
            raise ValueError('0x%02x is not spare: %s' % (offset, FORBIDDEN[offset]))
        if offset not in SPARE_BYTES:
            raise ValueError('0x%02x is not one of the 44 spare bytes' % offset)
        p[offset] = _byte(value, 'spare 0x%02x' % offset)
    for key, value in spec.get('unvalidated', {}).items():
        offset = _offset(key)
        if offset not in UNVALIDATED:
            raise ValueError('0x%02x is not a MAIN-written unvalidated byte' % offset)
        p[offset] = _byte(value, 'byte 0x%02x' % offset)
    if 'histogram' in spec:
        h = spec['histogram']
        clash = {_offset(k) for k in spec.get('spare', {})} & (set(SIGNATURE_BYTES) | set(BIN_BYTES))
        if clash:
            raise ValueError('histogram overlaps spare bytes %s' % sorted(clash))
        page = _byte(h.get('page', HISTOGRAM_PAGE), 'histogram page')
        p[1:4] = bytes(SIGNATURE + (page,))
        for offset, value in pack_bins(h.get('bins', [0] * BINS)).items():
            p[offset] = value
    return bytes(p)


def wire_frame(payload, route=2):
    """256-byte SPI0 frame: channel 8, route, u16le length, trailer 1/1, sealed."""
    if len(payload) != 112 or payload[0] != 4:
        raise ValueError('Expected a 112-byte tag-4 payload')
    raw = bytearray(zs.FRAME_SIZE)
    raw[0:4] = bytes((zs.TOP_CHANNEL, route)) + len(payload).to_bytes(2, 'little')
    raw[8:8 + len(payload)] = payload
    raw[252:254] = b'\1\1'
    return zs.seal(raw)


def frames_from_spec(spec, allow_invalid=False):
    """Expand a spec into zs.Frame objects in send order."""
    items = spec.get('frames', [spec]) if isinstance(spec, dict) else None
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise ValueError('spec must be a frame object or {"frames": [...]}')
    frames, previous = [], None
    for item in items:
        payload = build_payload(item, previous, allow_invalid)
        repeat = item.get('repeat', 1)
        if not isinstance(repeat, int) or not 1 <= repeat <= 1000:
            raise ValueError('repeat must be 1..1000')
        for _ in range(repeat):
            frames.append(zs.parse_wire(wire_frame(payload), len(frames)))
        previous = payload
    return frames


def load_spec(path):
    return json.loads(Path(path).read_text())


def value_ranges(values):
    runs, start = [], None
    for v in values:
        if start is None:
            start = end = v
        elif v == end + 1:
            end = v
        else:
            runs.append((start, end))
            start = end = v
    runs.append((start, end))
    return ','.join(str(a) if a == b else '%d..%d' % (a, b) for a, b in runs)


def describe_fields():
    lines = ['offset kind        allowed                area']
    for offset, (kind, area) in FIELDS.items():
        lines.append('0x%02x   %-11s %-22s %s' % (offset, kind, value_ranges(KINDS[kind]), area))
    lines.append('spare (any value): ' + ' '.join('0x%02x' % o for o in SPARE_BYTES))
    lines.append('unvalidated MAIN bytes: ' + ' '.join('0x%02x' % o for o in UNVALIDATED))
    lines.append('forbidden as spare: ' + '; '.join('0x%02x %s' % kv for kv in FORBIDDEN.items()))
    return '\n'.join(lines)


# --- demo sequence ------------------------------------------------------------

DEMO_STATUS = {  # a self-made status screen inside the validator ranges
    0x05: 1, 0x10: 255, 0x11: 1, 0x12: 2, 0x13: 5, 0x14: 0, 0x1C: 1, 0x1D: 5, 0x1E: 6,
    0x20: 1, 0x24: 1, 0x2C: 2, 0x2D: 1, 0x2E: 1, 0x2F: 1, 0x30: 0, 0x31: 3, 0x38: 3, 0x39: 1,
    0x40: 1, 0x48: 1, 0x4C: 255, 0x4D: 255, 0x4E: 6, 0x4F: 4, 0x50: 0, 0x51: 255,
    0x58: 1, 0x64: 1, 0x65: 1, 0x67: 255, 0x68: 9, 0x69: 8, 0x6A: 1,
}


def demo_spec():
    """Stock status, several histograms (one repeated), an unknown page id,
    then the signature removed. Bins are made-up shapes, not image data."""
    status = {'0x%02x' % k: v for k, v in DEMO_STATUS.items()}
    hist = lambda bins: dict(histogram=dict(bins=bins))
    two_peaks = [max(a, b) for a, b in zip(shaped_bins(14, 4, 11), shaped_bins(50, 5, 15))]
    clipped = shaped_bins(60, 6, 15)
    clipped[63] = 15
    return dict(frames=[
        dict(base='blank', fields=status),                 # 0 stock status
        hist(shaped_bins(20, 6)),                         # 1 histogram page
        dict(repeat=1),                                   # 2 same payload: no redraw
        hist(shaped_bins(32, 8)),                         # 3 bins only: redraw
        hist(shaped_bins(44, 5, 13)),                     # 4
        hist(two_peaks),                                  # 5
        hist(clipped),                                    # 6
        dict(fields={'0x31': 5}),                         # 7 status change under the page
        dict(histogram=dict(bins=clipped, page=2)),       # 8 unknown page: stock
        dict(base='blank', fields=status),                # 9 signature removed: stock
    ])


def _sheet_png(framebuffers, columns, scale, gap=4):
    """Grayscale contact sheet of 128x96 1bpp framebuffers (lit = white)."""
    rows_n = (len(framebuffers) + columns - 1) // columns
    width = columns * (zs.WIDTH + gap) * scale - gap * scale
    height = rows_n * (zs.HEIGHT + gap) * scale - gap * scale
    pixels = bytearray([64]) * (width * height)
    for n, fb in enumerate(framebuffers):
        ox = (n % columns) * (zs.WIDTH + gap) * scale
        oy = (n // columns) * (zs.HEIGHT + gap) * scale
        for y in range(zs.HEIGHT * scale):
            for x in range(zs.WIDTH * scale):
                px, py = x // scale, y // scale
                lit = fb[py * 16 + px // 8] & (0x80 >> (px % 8))
                pixels[(oy + y) * width + ox + x] = 255 if lit else 0
    raw = b''.join(b'\0' + bytes(pixels[y * width:(y + 1) * width]) for y in range(height))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def render_demo(image, patch, directory, scale=4):
    """Render demo_spec() with the patched and the stock image into an ignored
    directory: frames.bin, patched/, stock/, demo-sheet.png, demo.json."""
    directory = zs.private_path(directory)
    frames = frames_from_spec(demo_spec())
    zs.write_frames(frames, directory / 'frames.bin')
    fbs = dict(patched=[], stock=[])
    patched = zs.render_frames(frames, zs.Ex1840Renderer(image, patch=patch), directory / 'patched',
                               scale, fbs['patched'])
    stock = zs.render_frames(frames, zs.Ex1840Renderer(image), directory / 'stock', scale, fbs['stock'])
    (directory / 'demo-sheet.png').write_bytes(_sheet_png(fbs['patched'] + fbs['stock'], len(frames), 2))
    records = [dict(frame=i, signature=f.payload[1:4].hex(), patched_redraw=p['redraw'],
                    stock_redraw=s['redraw'], patched_lit=p['lit_pixels'], stock_lit=s['lit_pixels'],
                    equal_to_stock=p['framebuffer_sha256'] == s['framebuffer_sha256'],
                    validator_ok=p['validator_ok'] and s['validator_ok'])
               for i, (f, p, s) in enumerate(zip(frames, patched['records'], stock['records']))]
    summary = dict(frames=len(frames), patched_redraws=patched['redraws'], stock_redraws=stock['redraws'],
                   sheet='demo-sheet.png: top row patched, bottom row stock',
                   private='Nikon firmware output; keep in ignored paths', records=records)
    (directory / 'demo.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary
