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
"""
import argparse
import hashlib
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import re
import struct

PREFIX = 'Z7_SHOULDER_WIRE source=guest-main-firmware spi=0 '
FRAME_SIZE = 256
TOP_CHANNEL = 8
TAG_LENGTHS = {1: 20, 4: 112}
_LINE = re.compile(r'index=(\d+) .*?vtime_ns=(-?\d+) data=([0-9a-f]{512})')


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
    return [parse_wire(data[i:i + FRAME_SIZE], i // FRAME_SIZE)
            for i in range(0, len(data), FRAME_SIZE)]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--log', type=Path, help='QEMU log containing Z7_SHOULDER_WIRE lines')
    parser.add_argument('--frames', type=Path, required=True,
                        help='raw frame file to write (with --log) or to summarize')
    a = parser.parse_args()
    if a.log:
        frames, rejected = read_log(a.log)
        summary = write_frames(frames, a.frames)
        summary['rejected_lines'] = rejected
    else:
        frames = read_frames(a.frames)
        summary = dict(frames=len(frames), records=[f.summary() for f in frames])
    print(json.dumps({k: v for k, v in summary.items() if k != 'records'}, indent=2))
    for f in frames:
        print(f'#{f.index} ch={f.channel} route={f.route} len={f.length} tag={f.tag} '
              f'sum={f.checksum:02x} trailer={f.trailer[0]}/{f.trailer[1]} valid={int(f.valid)}')


if __name__ == '__main__':
    main()
