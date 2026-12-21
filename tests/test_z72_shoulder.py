# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic Z 7II top-display frame parser/checksum tests; no firmware or captures."""
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import z72_shoulder as zs


def wire(*, channel=8, route=2, tag=4, length=None, trailer=(1, 1), fill=0):
    data = bytearray(256)
    length = zs.TAG_LENGTHS.get(tag, 0) if length is None else length
    data[0:2] = bytes((channel, route))
    data[2:4] = length.to_bytes(2, 'little')
    data[8] = tag
    for i in range(9, 8 + min(length, 240)):
        data[i] = (i * 37 + fill) & 255
    data[252:254] = bytes(trailer)
    return zs.seal(data)


def line(raw, index=1, vtime=5):
    f = zs.parse_wire(raw)
    return (f'{zs.PREFIX}index={index} channel={f.channel} route={f.route} length={f.length} '
            f'tag={f.tag} sum={f.checksum:02x} trailer={f.trailer[0]}/{f.trailer[1]} '
            f'valid={int(f.valid)} vtime_ns={vtime} data={raw.hex()}\n')


class FrameTests(unittest.TestCase):
    def test_tag4_snapshot(self):
        f = zs.parse_wire(wire())
        self.assertTrue(f.valid)
        self.assertEqual((f.channel, f.route, f.length, f.tag, f.checksum), (8, 2, 112, 4, 255))
        self.assertEqual(len(f.payload), 112)
        self.assertEqual(f.payload[0], 4)
        self.assertEqual(sum(wire()) % 256, 255)

    def test_tag1_record(self):
        f = zs.parse_wire(wire(tag=1, trailer=(3, 2)))
        self.assertTrue(f.valid)
        self.assertEqual((f.length, len(f.payload)), (20, 20))

    def test_rejections(self):
        cases = {
            'checksum': bytearray(wire()),
            'channel': wire(channel=5),
            'length': wire(length=111),
            'tag': wire(tag=5, length=112),
            'tag1-length': wire(tag=1, length=112),
            'trailer-zero': wire(trailer=(1, 0)),
            'trailer-order': wire(trailer=(1, 2)),
        }
        cases['checksum'][40] ^= 1
        for name, raw in cases.items():
            with self.subTest(name):
                self.assertFalse(zs.parse_wire(raw).valid)
        for size in (255, 257):
            with self.assertRaises(ValueError):
                zs.parse_wire(bytes(size))

    def test_seal(self):
        raw = bytearray(256)
        raw[0] = 8
        self.assertEqual(sum(zs.seal(raw)) % 256, 255)


class LogTests(unittest.TestCase):
    def test_log_roundtrip(self):
        frames = [wire(), wire(fill=1), wire(tag=1), wire(channel=8, length=111)]
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'qemu.log'
            text = 'Z7_SPI0_TX words=16 data=0208\n'
            text += ''.join(line(raw, i + 1, 100 * i) for i, raw in enumerate(frames))
            text += zs.PREFIX + 'index=9 data=00\n'                # malformed
            text += line(wire())[:-40] + '\n'                       # truncated
            text += line(wire()).replace('\n', '\r\n')              # CRLF accepted
            log.write_text(text)
            parsed, rejected = zs.read_log(log)
            self.assertEqual(rejected, 2)
            self.assertEqual(len(parsed), 5)
            self.assertEqual([f.valid for f in parsed], [True, True, True, False, True])
            self.assertEqual([f.index for f in parsed[:4]], [1, 2, 3, 4])
            out = Path(directory) / 'frames.bin'
            summary = zs.write_frames(parsed, out)
            self.assertEqual(out.stat().st_size, 5 * 256)
            self.assertEqual(summary['tags'], {'1': 1, '4': 3})
            self.assertEqual(summary['distinct_payloads'], 3)
            self.assertTrue(Path(str(out) + '.json').exists())
            again = zs.read_frames(out)
            self.assertEqual([f.raw for f in again], [f.raw for f in parsed])
            out.write_bytes(bytes(300))
            with self.assertRaises(ValueError):
                zs.read_frames(out)

    def test_unrelated_and_uppercase(self):
        self.assertIsNone(zs.parse_line('Z7_SHOULDER_FRAME source=guest-main-firmware spi=0 data=00'))
        with self.assertRaises(ValueError):
            zs.parse_line(line(wire()).replace(wire().hex(), wire().hex().upper()))


if __name__ == '__main__':
    unittest.main()
