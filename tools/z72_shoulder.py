# SPDX-License-Identifier: GPL-2.0-or-later
"""Z 7II top-display (shoulder) SPI0 frames observed from MAIN.

The QEMU board's passive observer (qemu/nikon-z7-shoulder.h, ported from
ExMikuPro's WonderLantern z7-qemu PR #5) prints one Z7_SHOULDER_WIRE line per
completed 256-byte channel-8 SPI0 frame. This module parses those lines and
writes a raw frame file: concatenated 256-byte wire frames, in send order, plus
a JSON summary. Frames are guest output and stay in ignored local paths.

Wire format: byte 0 channel (8 = top display), byte 1 route, u16le length at
+2, opaque u16 at +4/+6, payload from +8 whose first byte is the tag. Tag 4 is
the 112-byte status snapshot, tag 1 a 20-byte record. The 256 bytes sum to
255 mod 256 and trailer bytes satisfy 252 >= 253 > 0.

Rendering (--render): valid tag-4 snapshots are replayed through the original
ex1840 01.30.00 top-display code in Unicorn: receive 0x0802BC38, publish
0x0802E074, then the native display handler 0x0802DFAC. That handler runs the
65-field validator 0x0802BCB4, the change compare 0x0802C328 (mode 0) and
clear+compose 0x0802C604 into the native 128x96 1bpp framebuffer 0x20018BB8.
The replay is ported from WonderLantern z7-qemu tools/shoulder_display.py
(ExMikuPro, pull request #5, GPL-2.0-or-later) and its z6-qemu origin. The
ex1840 image comes from the user's own package (tools/z72_firmware.py) and is
checked by SHA-256. No firmware, font or framebuffer is embedded here.
This is function-level replay, not MCU emulation: no RTOS, no panel timing.
Event posting is suppressed and error posts are recorded. Rendered PNGs are
Nikon firmware output: keep them private (ignored paths only).

--inject/--set build synthetic frames offline (z72_shoulder_inject.py).
--patch histogram renders with an in-memory research patch of ex1840
(z72_shoulder_patch.py); it never writes an update container.
"""
import argparse
import binascii
import hashlib
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import re
import struct
import subprocess
import zlib

from z72_firmware import EX_BASE, EX_IMAGE_SHA, EX_MEMBER_SHA, EX_MEMBER_SIZE

PREFIX = 'Z7_SHOULDER_WIRE source=guest-main-firmware spi=0 '
FRAME_SIZE = 256
TOP_CHANNEL = 8
TAG_LENGTHS = {1: 20, 4: 112}
_LINE = re.compile(r'index=(\d+) .*?vtime_ns=(-?\d+) data=([0-9a-f]{512})')
ROOT = Path(__file__).resolve().parents[1]


def private_path(path):
    """Guest output must stay out of tracked files: refuse unignored repo paths."""
    path = Path(path).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError:
        return path
    ignored = subprocess.run(['git', '-C', str(ROOT), 'check-ignore', '-q', str(path)],
                             stderr=subprocess.DEVNULL)
    if ignored.returncode == 1:  # 128: not a Git checkout; nothing can be staged
        raise ValueError(f'{path} is inside the repository and not ignored; use .local/')
    return path


@dataclass(frozen=True)
class Frame:
    raw: bytes
    channel: int
    route: int
    length: int
    field_04: int
    field_06: int
    tag: int
    checksum: int
    trailer: tuple
    valid: bool
    index: int = 0
    vtime_ns: int = 0

    @property
    def payload(self):
        return self.raw[8:8 + min(self.length, 240)]

    def summary(self):
        data = asdict(self)
        data.pop('raw')
        data['trailer'] = '%d/%d' % self.trailer
        data['checksum'] = '%02x' % self.checksum
        data['payload_sha256'] = hashlib.sha256(self.payload).hexdigest()
        return data


def checksum(raw):
    return sum(raw) & 255


def seal(raw):
    """Return raw with byte 255 set so the frame sums to 255 (test helper)."""
    data = bytearray(raw)
    data[255] = (255 - sum(data[:255])) & 255
    return bytes(data)


def parse_wire(raw, index=0, vtime_ns=0):
    """Decode one 256-byte frame. Never raises for well-sized input; see .valid."""
    raw = bytes(raw)
    if len(raw) != FRAME_SIZE:
        raise ValueError('A wire frame is exactly 256 bytes')
    channel, route, length, field_04, field_06 = struct.unpack_from('<BBHHH', raw)
    tag = raw[8]
    valid = (channel == TOP_CHANNEL and checksum(raw) == 255 and
             raw[252] >= raw[253] > 0 and TAG_LENGTHS.get(tag) == length)
    return Frame(raw, channel, route, length, field_04, field_06, tag,
                 checksum(raw), (raw[252], raw[253]), valid, index, vtime_ns)


def parse_line(line):
    """Parse one observer line; None for unrelated lines, ValueError if malformed."""
    line = line.rstrip('\r\n')
    if not line.startswith(PREFIX):
        return None
    match = _LINE.search(line)
    if not match or not line.endswith(match.group(3)):
        raise ValueError('Malformed Z7_SHOULDER_WIRE record')
    return parse_wire(bytes.fromhex(match.group(3)), int(match.group(1)), int(match.group(2)))


def read_log(path):
    frames, rejected = [], 0
    with Path(path).open('r', encoding='utf-8', errors='replace') as stream:
        for line in stream:
            try:
                frame = parse_line(line)
            except ValueError:
                rejected += 1
                continue
            if frame is not None:
                frames.append(frame)
    return frames, rejected


def write_frames(frames, path):
    """Write concatenated raw frames to path and a summary to path + '.json'."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b''.join(f.raw for f in frames))
    summary = dict(format='concatenated 256-byte SPI0 wire frames, channel 8',
                   frames=len(frames), valid=sum(f.valid for f in frames),
                   tags={str(t): sum(f.tag == t and f.valid for f in frames) for t in TAG_LENGTHS},
                   distinct_payloads=len({f.payload for f in frames if f.valid}),
                   records=[f.summary() for f in frames])
    Path(str(path) + '.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def read_frames(path):
    data = Path(path).read_bytes()
    if len(data) % FRAME_SIZE:
        raise ValueError('Frame file length is not a multiple of 256')
    frames = [parse_wire(data[i:i + FRAME_SIZE], i // FRAME_SIZE)
              for i in range(0, len(data), FRAME_SIZE)]
    # Observer index and virtual time live in the JSON summary written beside
    # the frames; use them only if that summary describes exactly these frames.
    try:
        records = json.loads(Path(str(path) + '.json').read_text())['records']
    except (OSError, ValueError, KeyError, TypeError):
        return frames
    if (isinstance(records, list) and len(records) == len(frames) and all(
            isinstance(r, dict) and r.get('payload_sha256') == f.summary()['payload_sha256']
            and isinstance(r.get('index'), int) and isinstance(r.get('vtime_ns'), int)
            for r, f in zip(records, frames))):
        frames = [parse_wire(f.raw, r['index'], r['vtime_ns']) for r, f in zip(records, frames)]
    return frames


# --- ex1840 renderer replay ------------------------------------------------

EX_SIZE = 0x80000
SRAM, SRAM_SIZE = 0x20000000, 0x40000
STOP, STACK = 0x2003EFF0, 0x2003B000
WIDTH, HEIGHT, FB_SIZE = 128, 96, 0x600
STATE_SIZE = 0x72           # 112-byte snapshot + u16le length appended by publish
# Startup scatter table: (source, destination, length, function), 7 entries.
STARTUP_TABLE, STARTUP_COPY, STARTUP_DECOMPRESS, STARTUP_ZERO = (
    0x080038CC, 0x08003894, 0x08003838, 0x080038B0)
INIT_SOURCE, INIT_DEST, INIT_LENGTH = 0x08051BA8, 0x2000D000, 0x1E10
INIT_SHA = 'f3b55ca560196c8eed118e0b70b0c14843d3bd2960358955caca38454ce06011'
OBJECT_TABLE = 0x2000E984   # 54 renderer accessor pointers
OBJECT_POINTER_SLOTS = (0x0802C414, 0x0802C47C, 0x0802C51C, 0x0802C584, 0x0802C600,
                        0x0802C804, 0x0802C8BC, 0x0802C99C, 0x0802CB54, 0x0802CE44,
                        0x0802CEB0, 0x0802CFE4, 0x0802D150, 0x0802D270, 0x0802E06C)
RECEIVE, PUBLISH, PUBLISH_ARG, PUBLISHED_STATE = 0x0802BC38, 0x0802E074, 0x20013FC6, 0x20018AD4
HANDLER, VALIDATOR, COMPARE, CLEAR_COMPOSE = 0x0802DFAC, 0x0802BCB4, 0x0802C328, 0x0802C604
FLUSH, NATIVE_FB, DISPLAY_BLOCK = 0x0802D9A4, 0x20018BB8, 0x20018A84
# Handler literals and return points (after each BL/BLX) used for the report.
HANDLER_LITERALS = {0x0802E068: DISPLAY_BLOCK, 0x0802E06C: OBJECT_TABLE, 0x0802E070: NATIVE_FB}
AFTER_VALIDATOR, AFTER_MODE, AFTER_COMPARE = 0x0802DFB8, 0x0802DFDE, 0x0802E00E
FIELD_OFFSETS, FIELD_CHECKERS, FIELD_COUNT = 0x2000E940, 0x2000EA88, 65
EVENT_POST, ERROR_POST, VALIDATION_ERROR = 0x080214FE, 0x0802146C, 0x426A
REQUEST, SOURCE = 0x20031000, 0x20031100


def load_ex1840(path):
    """Return the 512 KiB ex1840 image from a decoded image or package member."""
    data = Path(path).read_bytes()
    if len(data) == EX_MEMBER_SIZE:
        if hashlib.sha256(data).hexdigest() != EX_MEMBER_SHA or binascii.crc_hqx(data, 0):
            raise ValueError('Unsupported ex1840 member SHA-256 or CRC')
        data = data[:-2]
    if len(data) != EX_SIZE:
        raise ValueError('Invalid ex1840 image length')
    if hashlib.sha256(data).hexdigest() != EX_IMAGE_SHA:
        raise ValueError('Unsupported ex1840 image SHA-256 (needs C 1.70 ex1840 01.30.00)')
    return data


def ex1840_from_package(package, reference):
    """Extract ex1840 from the user's own C 1.70 package (see z72_firmware.py)."""
    from z72_firmware import decode
    return load_ex1840_bytes(decode(package, reference)[1])


def load_ex1840_bytes(data):
    if len(data) != EX_SIZE or hashlib.sha256(data).hexdigest() != EX_IMAGE_SHA:
        raise ValueError('Unsupported ex1840 image SHA-256')
    return bytes(data)


class Ex1840Renderer:
    """Original ex1840 top-display handler in Unicorn. State persists between
    frames, so the native change compare decides whether a frame redraws."""

    def __init__(self, image, patch=None, flash_alias=True):
        """image is the stock ex1840; patch (z72_shoulder_patch.HistogramPatch)
        supplies an in-memory patched copy of that same image to execute.

        flash_alias maps a read-only copy of the executed image at 0x00000000.
        The glyph lookup 0x0802D2B0 returns 0 for some digit codes (11/12 in
        0x5B-0x5D) and 0x0802D3A4 then reads a descriptor at address 0..7. A
        Cortex-M MCU with flash at 0x08000000 normally aliases boot memory
        (flash) at 0, so those reads return vector-table bytes instead of
        faulting [I]. Reads of the alias are counted per frame as alias_reads.
        flash_alias=False leaves 0 unmapped, so such frames raise UcError."""
        self.image = load_ex1840_bytes(image)
        self.patch = patch
        if patch is not None and patch.base_sha256 != EX_IMAGE_SHA:
            raise ValueError('Patch was not built from the supported ex1840 image')
        from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                             UC_PROT_READ, UC_PROT_EXEC, UC_HOOK_CODE, UC_HOOK_MEM_READ)
        from unicorn import arm_const
        self.A = arm_const
        word = lambda address: struct.unpack_from('<I', self.image, address - EX_BASE)[0]
        if not all(word(slot) == OBJECT_TABLE for slot in OBJECT_POINTER_SLOTS):
            raise ValueError('Unexpected renderer accessor literal')
        if any(word(a) != v for a, v in HANDLER_LITERALS.items()):
            raise ValueError('Unexpected display handler literal')
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(EX_BASE, EX_SIZE)
        uc.mem_write(EX_BASE, self.image if patch is None else patch.image)
        uc.mem_protect(EX_BASE, EX_SIZE, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_map(SRAM, SRAM_SIZE)
        self.flash_alias = flash_alias
        if flash_alias:
            uc.mem_map(0, EX_SIZE, UC_PROT_READ)
            uc.mem_write(0, self.image if patch is None else patch.image)
        self.calls = 0
        entries = [struct.unpack_from('<4I', self.image, STARTUP_TABLE - EX_BASE + 16 * i)
                   for i in range(8)]
        if (entries[7][0] != 0 or entries[1] != (INIT_SOURCE, INIT_DEST, INIT_LENGTH, STARTUP_DECOMPRESS)
                or any(e[3] != STARTUP_ZERO for e in entries[3:7])):
            raise ValueError('Unexpected startup scatter layout')
        for src, dst, length, function in entries[:7]:
            if not (SRAM <= dst and dst + length <= SRAM + SRAM_SIZE):
                raise ValueError('Startup destination outside mapped SRAM')
            if function not in (STARTUP_COPY, STARTUP_DECOMPRESS, STARTUP_ZERO):
                raise ValueError('Unknown startup function 0x%08X' % function)
            self.call(function, 0 if function == STARTUP_ZERO else src, dst, length)
        self.data_sha256 = hashlib.sha256(bytes(uc.mem_read(INIT_DEST, INIT_LENGTH))).hexdigest()
        if self.data_sha256 != INIT_SHA:
            raise ValueError('Unexpected native initialized-data SHA-256')
        table = struct.unpack('<54I', bytes(uc.mem_read(OBJECT_TABLE, 216)))
        if not all(v & 1 and EX_BASE <= (v & ~1) < EX_BASE + EX_SIZE for v in table):
            raise ValueError('Renderer accessor table is not valid')
        self.field_offsets = bytes(uc.mem_read(FIELD_OFFSETS, FIELD_COUNT))
        self.trace = {}

        def post(uc, address, size, user):
            # No MCU RTOS: events are dropped, error posts are recorded.
            key = 'events' if address == EVENT_POST else 'errors'
            r0, r1 = uc.reg_read(arm_const.UC_ARM_REG_R0), uc.reg_read(arm_const.UC_ARM_REG_R1)
            self.trace.setdefault(key, []).append([r0, r1])
            uc.reg_write(arm_const.UC_ARM_REG_PC, uc.reg_read(arm_const.UC_ARM_REG_LR))

        def observe(uc, address, size, user):
            r0 = uc.reg_read(arm_const.UC_ARM_REG_R0)
            if address in (CLEAR_COMPOSE, FLUSH):
                name = 'composes' if address == CLEAR_COMPOSE else 'flushes'
                self.trace[name] = self.trace.get(name, 0) + 1
            else:
                self.trace[{AFTER_VALIDATOR: 'validator', AFTER_MODE: 'mode',
                            AFTER_COMPARE: 'compare'}[address]] = r0

        def alias_read(uc, access, address, size, value, user):
            self.trace['alias_reads'] = self.trace.get('alias_reads', 0) + 1

        if flash_alias:
            uc.hook_add(UC_HOOK_MEM_READ, alias_read, begin=0, end=EX_SIZE - 1)
        for address in (EVENT_POST, ERROR_POST):
            uc.hook_add(UC_HOOK_CODE, post, begin=address, end=address)
        for address in (CLEAR_COMPOSE, FLUSH, AFTER_VALIDATOR, AFTER_MODE, AFTER_COMPARE):
            uc.hook_add(UC_HOOK_CODE, observe, begin=address, end=address)

    def call(self, address, *args):
        A, uc = self.A, self.uc
        for reg, value in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), args):
            uc.reg_write(reg, value)
        uc.reg_write(A.UC_ARM_REG_SP, STACK)
        uc.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        # Unmapped or protected accesses raise UcError.
        uc.emu_start(address | 1, STOP, timeout=2000000, count=4000000)
        if uc.reg_read(A.UC_ARM_REG_PC) != STOP:
            raise RuntimeError('ex1840 function exceeded instruction budget')
        self.calls += 1
        return uc.reg_read(A.UC_ARM_REG_R0)

    def handle(self, payload):
        """Receive, publish and run the native display handler for one snapshot."""
        payload = bytes(payload)
        if len(payload) != 112 or payload[0] != 4:
            raise ValueError('Expected a channel 8 tag 4 112-byte snapshot')
        self.uc.mem_write(SOURCE, payload)
        self.uc.mem_write(REQUEST, struct.pack('<HHI', len(payload), 0, SOURCE))
        self.call(RECEIVE, REQUEST)
        self.call(PUBLISH, PUBLISH_ARG)
        state = bytes(self.uc.mem_read(PUBLISHED_STATE, STATE_SIZE))
        if state != payload + struct.pack('<H', len(payload)):
            raise RuntimeError('Native ingress/publication did not preserve the snapshot')
        self.trace = {}
        self.call(HANDLER)
        t = self.trace
        fb = bytes(self.uc.mem_read(NATIVE_FB, FB_SIZE))
        # The validator returns state[0x70] (0x70) when all 65 fields pass,
        # otherwise the offset of the first failing field. The handler draws
        # either way; a failure posts error 0x426A unless already posted.
        validator = t.get('validator')
        failed = None if validator == state[0x70] else validator
        return dict(fb=fb, validator_return=validator, validator_ok=failed is None,
                    failed_field=None if failed is None else '0x%02x' % failed,
                    mode=t.get('mode'), compare_equal=None if 'compare' not in t else bool(t['compare']),
                    redraw=t.get('composes', 0) > 0, composes=t.get('composes', 0),
                    flushes=t.get('flushes', 0),
                    mcu_errors=['0x%04x:0x%08x' % tuple(e) for e in t.get('errors', [])],
                    events_suppressed=len(t.get('events', [])),
                    alias_reads=t.get('alias_reads', 0))

    def evidence(self):
        patch = {} if self.patch is None else dict(patch=self.patch.evidence())
        return dict(renderer='original ex1840 01.30.00 display handler 0x0802dfac', **patch,
                    ex1840_image_sha256=EX_IMAGE_SHA, initialized_data_sha256=self.data_sha256,
                    width=WIDTH, height=HEIGHT, format='1bpp row-major MSB-first, 1 = lit',
                    framebuffer=hex(NATIVE_FB), validated_fields=FIELD_COUNT,
                    full_mcu_emulated=False, rtos=False, panel_transfer_modelled=False,
                    flash_alias_at_0=self.flash_alias)


def lit_pixels(fb):
    return sum(bin(b).count('1') for b in fb)


def framebuffer_png(fb, scale=1):
    """Grayscale PNG of a 128x96 1bpp framebuffer; lit pixels are white."""
    if len(fb) != FB_SIZE or not 1 <= scale <= 16:
        raise ValueError('Expected a 1536-byte framebuffer and scale 1..16')
    rows = []
    for y in range(HEIGHT):
        line = bytes(255 if fb[y * 16 + x // 8] & (0x80 >> (x % 8)) else 0
                     for x in range(WIDTH) for _ in range(scale))
        rows += [b'\0' + line] * scale

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', WIDTH * scale, HEIGHT * scale, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(rows), 9)) + chunk(b'IEND', b''))


def render_frames(frames, renderer, output, scale=4, framebuffers=None):
    """Render every valid tag-4 frame in send order into output.

    Writes shoulder-NNN.png (128x96), shoulder-NNN-<scale>x.png, shoulder-NNN.json
    and shoulder-render.json. NNN is the frame's position in the capture.
    Frames that are invalid or not tag 4 are listed as skipped. If framebuffers
    is a list, each rendered framebuffer is appended to it.
    """
    output = private_path(output)
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for number, frame in enumerate(frames):
        base = dict(frame=number, observer_index=frame.index, vtime_ns=frame.vtime_ns,
                    tag=frame.tag, wire_valid=frame.valid,
                    payload_sha256=hashlib.sha256(frame.payload).hexdigest())
        if not frame.valid or frame.tag != 4:
            base.update(rendered=False, reason='invalid frame' if not frame.valid
                        else 'tag %d has no display handler replay' % frame.tag)
            records.append(base)
            continue
        result = renderer.handle(frame.payload)
        fb = result.pop('fb')
        if framebuffers is not None:
            framebuffers.append(fb)
        stem = 'shoulder-%03d' % number
        files = {stem + '.png': framebuffer_png(fb)}
        if scale != 1:
            files['%s-%dx.png' % (stem, scale)] = framebuffer_png(fb, scale)
        for name, data in files.items():
            (output / name).write_bytes(data)
        base.update(rendered=True, **result, lit_pixels=lit_pixels(fb),
                    framebuffer_sha256=hashlib.sha256(fb).hexdigest(),
                    png={name: hashlib.sha256(data).hexdigest() for name, data in files.items()})
        (output / (stem + '.json')).write_text(json.dumps(base, indent=2) + '\n')
        records.append(base)
    summary = dict(evidence=renderer.evidence(), frames=len(frames),
                   rendered=sum(r['rendered'] for r in records),
                   redraws=sum(r.get('redraw', False) for r in records),
                   validator_failures=sum(r['rendered'] and not r['validator_ok'] for r in records),
                   private='Nikon firmware output; keep in ignored paths', records=records)
    (output / 'shoulder-render.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def render_capture(frames_path, ex1840, output, scale=4):
    """Render a raw frame file with a decoded ex1840 path (used by z72_boot)."""
    return render_frames(read_frames(frames_path), Ex1840Renderer(load_ex1840(ex1840)), output, scale)


def write_patched_image(patch, directory):
    """Write the in-memory research image (no CRC trailer, no update name) and
    its description into an ignored directory. Not a flashable container."""
    directory = private_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    image = directory / 'ex1840-histogram-research.img'
    image.write_bytes(patch.image)
    report = dict(patch.evidence(), file=image.name,
                  note='raw 512 KiB image for emulation only; no package member, '
                       'no CRC trailer, never flash', listing=patch.listing.splitlines())
    (directory / 'ex1840-histogram-research.json').write_text(json.dumps(report, indent=2) + '\n')
    return image


def _parse_set(text):
    key, sep, value = text.partition('=')
    if not sep:
        raise argparse.ArgumentTypeError('expected OFFSET=VALUE')
    try:
        return int(key, 0), int(value, 0)
    except ValueError:
        raise argparse.ArgumentTypeError('expected integers in OFFSET=VALUE') from None


def _parse_bins(text):
    try:
        bins = [int(v, 0) for v in text.split(',')]
    except ValueError:
        raise argparse.ArgumentTypeError('expected 64 comma-separated values') from None
    if len(bins) != 64 or not all(0 <= v <= 15 for v in bins):
        raise argparse.ArgumentTypeError('expected 64 comma-separated values 0..15')
    return bins


def _set_spec(pairs, bins):
    import z72_shoulder_inject as zi
    frame = dict(fields={}, spare={}, unvalidated={})
    for offset, value in pairs:
        group = ('fields' if offset in zi.FIELDS else 'spare' if offset in zi.SPARE_BYTES
                 else 'unvalidated')
        frame[group][offset] = value
    if bins is not None:
        frame['histogram'] = dict(bins=bins)
    return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--log', type=Path, help='QEMU log containing Z7_SHOULDER_WIRE lines')
    parser.add_argument('--frames', type=Path,
                        help='raw frame file to write (with --log/--inject/--set) or to summarize/render')
    parser.add_argument('--render', type=Path, metavar='DIR',
                        help='render valid tag-4 frames with the original ex1840 code into DIR')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--ex1840', type=Path, default=ROOT / '.local/z72/ex1840.bin',
                        help='decoded ex1840 image or member (default: .local/z72/ex1840.bin)')
    source.add_argument('--package', type=Path, help="user's own Z 7II C 1.70 package")
    parser.add_argument('--reference', type=Path, help='reference checkout for --package (z72_firmware.py)')
    parser.add_argument('--scale', type=int, default=4, choices=range(1, 17), metavar='1..16',
                        help='extra scaled PNG per frame (default 4; 1 writes only 128x96)')
    synth = parser.add_argument_group('synthetic frames (offline; see z72_shoulder_inject.py)')
    synth.add_argument('--inject', type=Path, metavar='SPEC',
                       help='build frames from a JSON description instead of a capture')
    synth.add_argument('--set', type=_parse_set, action='append', metavar='OFF=VAL',
                       help='build one frame from a blank state with this byte set (repeatable)')
    synth.add_argument('--histogram', type=_parse_bins, metavar='B0,..,B63',
                       help="with --set: add the 'H','G',1 signature and these 64 4-bit bins")
    synth.add_argument('--allow-invalid', action='store_true',
                       help='allow field values outside the validator ranges')
    synth.add_argument('--describe-fields', action='store_true',
                       help='print the 65 validated fields and the spare bytes, then exit')
    research = parser.add_argument_group('research patch (in memory; never a flashable file)')
    research.add_argument('--patch', choices=['histogram'],
                          help='render with the in-memory histogram-page patch of ex1840')
    research.add_argument('--patched-image', type=Path, metavar='DIR',
                          help='with --patch: also write the raw research image to an ignored DIR')
    research.add_argument('--equivalence', type=int, metavar='N',
                          help='with --patch: trigger-off check over N>=300 states (M4a), then exit')
    research.add_argument('--demo', type=Path, metavar='DIR',
                          help='with --patch: render the histogram demo sequence into DIR, then exit')
    a = parser.parse_args()
    if a.describe_fields:
        import z72_shoulder_inject as zi
        print(zi.describe_fields())
        return
    if a.package and not a.reference:
        parser.error('--package requires --reference')
    if (a.patched_image or a.equivalence is not None or a.demo) and not a.patch:
        parser.error('--patched-image, --equivalence and --demo require --patch histogram')
    if a.equivalence is not None and a.equivalence < 300:
        parser.error('--equivalence needs at least 300 states')
    if a.histogram is not None and not a.set:
        a.set = []
    built = a.inject or a.set is not None
    if sum(map(bool, (a.log, built))) > 1:
        parser.error('use only one of --log, --inject or --set')
    if not (a.log or built or a.frames or a.equivalence is not None or a.demo or a.patched_image):
        parser.error('nothing to do: give --frames, --log, --inject, --set, --demo or --equivalence')
    if a.log and not a.frames:
        parser.error('--log requires --frames')
    if a.patch and (a.log or built or a.frames) and not a.render:
        parser.error('--patch with frames needs --render DIR')
    for path in (a.render, a.demo, a.patched_image):
        if path:
            private_path(path)

    def stock_image():
        return (ex1840_from_package(a.package, a.reference) if a.package
                else load_ex1840(a.ex1840))

    if a.patch and not (a.log or built or a.frames):
        import z72_shoulder_patch as zp
        image = stock_image()
        patch = zp.HistogramPatch(image)
        if a.patched_image:
            print('Research image (emulation only):', write_patched_image(patch, a.patched_image))
        if a.equivalence is not None:
            import z72_shoulder_inject as zi
            report = zp.equivalence(image, zp.equivalence_states(zi.field_values(), a.equivalence), patch)
            report['histogram'] = zp.histogram_check(image, zi.field_values(), patch=patch)
            print(json.dumps(report, indent=2))
            if report['mismatches'] or any(report['histogram'][k] for k in (
                    'reference_mismatches', 'status_rows_mismatches', 'missed_redraws')):
                raise SystemExit(1)
        if a.demo:
            import z72_shoulder_inject as zi
            summary = zi.render_demo(image, patch, a.demo, a.scale)
            print(json.dumps({k: v for k, v in summary.items() if k != 'records'}, indent=2))
        return

    if a.log:
        frames, rejected = read_log(a.log)
        summary = write_frames(frames, private_path(a.frames))
        summary['rejected_lines'] = rejected
    elif built:
        import z72_shoulder_inject as zi
        try:
            spec = zi.load_spec(a.inject) if a.inject else _set_spec(a.set, a.histogram)
            frames = zi.frames_from_spec(spec, a.allow_invalid)
        except ValueError as error:
            parser.error(str(error))
        summary = (write_frames(frames, private_path(a.frames)) if a.frames
                   else dict(frames=len(frames), records=[f.summary() for f in frames]))
        summary['synthetic'] = True
    else:
        frames = read_frames(a.frames)
        summary = dict(frames=len(frames), records=[f.summary() for f in frames])
    print(json.dumps({k: v for k, v in summary.items() if k != 'records'}, indent=2))
    for f in frames:
        print(f'#{f.index} ch={f.channel} route={f.route} len={f.length} tag={f.tag} '
              f'sum={f.checksum:02x} trailer={f.trailer[0]}/{f.trailer[1]} valid={int(f.valid)}')
    if a.render:
        image = stock_image()
        patch = None
        if a.patch:
            import z72_shoulder_patch as zp
            patch = zp.HistogramPatch(image)
            if a.patched_image:
                print('Research image (emulation only):', write_patched_image(patch, a.patched_image))
        result = render_frames(frames, Ex1840Renderer(image, patch=patch), a.render, a.scale)
        for r in result['records']:
            if r['rendered']:
                print(f"shoulder-{r['frame']:03d} validator_ok={int(r['validator_ok'])} "
                      f"redraw={int(r['redraw'])} lit={r['lit_pixels']} errors={r['mcu_errors']}")
            else:
                print(f"shoulder-{r['frame']:03d} skipped: {r['reason']}")
        print('Rendered', result['rendered'], 'redraws', result['redraws'], '->', private_path(a.render))


if __name__ == '__main__':
    main()
