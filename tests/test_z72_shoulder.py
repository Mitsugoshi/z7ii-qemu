# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic Z 7II top-display frame parser/checksum/renderer tests.

No firmware, capture or Nikon render is used or stored. The ex1840 replay test
runs only when Z72_EX1840 names the user's own decoded ex1840 image (or member)
and Unicorn is installed; it checks structural properties, not pixel hashes.
"""
import binascii
import builtins
import hashlib
import os
import struct
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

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


def decode_png(data):
    """Minimal decoder for the 8-bit grayscale, filter-0 PNGs written by the tool."""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    pos, chunks = 8, {}
    while pos < len(data):
        length, kind = struct.unpack_from('>I4s', data, pos)
        body = data[pos + 8:pos + 8 + length]
        assert struct.unpack_from('>I', data, pos + 8 + length)[0] == zlib.crc32(kind + body)
        chunks[kind] = chunks.get(kind, b'') + body
        pos += 12 + length
    width, height, depth, color = struct.unpack_from('>IIBB', chunks[b'IHDR'])
    assert (depth, color) == (8, 0)
    raw = zlib.decompress(chunks[b'IDAT'])
    rows = [raw[y * (width + 1):(y + 1) * (width + 1)] for y in range(height)]
    assert all(row[0] == 0 for row in rows)
    return width, height, [row[1:] for row in rows]


def synthetic_snapshot():
    """Self-made tag-4 state inside the validator ranges observed in ex1840:
    digit fields 1..9, enable flags 1, selector fields 2. Not a captured frame."""
    p = bytearray(112)
    p[0] = 4
    digits = (0x10, 0x11, 0x12, 0x13, 0x1d, 0x1e, 0x1f, 0x21, 0x22, 0x30, 0x31, 0x4c,
              0x4d, 0x4e, 0x4f, 0x50, 0x51, 0x5b, 0x5c, 0x5d, 0x67, 0x68, 0x69)
    for i, offset in enumerate(digits):
        p[offset] = i % 9 + 1
    for offset in (0x05, 0x14, 0x20, 0x25, 0x2e, 0x32, 0x49, 0x52, 0x6a, 0x6b, 0x6d):
        p[offset] = 1
    for offset in (0x0c, 0x0d, 0x0e, 0x18, 0x19, 0x1a, 0x1b, 0x24, 0x2c, 0x2d, 0x2f,
                   0x38, 0x40, 0x48, 0x4a, 0x58, 0x5a, 0x64, 0x65):
        p[offset] = 2
    return bytes(p)


def wire_for(payload):
    data = bytearray(256)
    data[0:4] = bytes((8, 2)) + len(payload).to_bytes(2, 'little')
    data[8:8 + len(payload)] = payload
    data[252:254] = b'\1\1'
    return zs.seal(data)


class FakeRenderer:
    def __init__(self):
        self.payloads = []

    def handle(self, payload):
        self.payloads.append(payload)
        fb = bytearray(zs.FB_SIZE)
        fb[0] = 0x80
        return dict(fb=bytes(fb), validator_return=0x70, validator_ok=True, failed_field=None,
                    mode=0, compare_equal=False, redraw=True, composes=1, flushes=1,
                    mcu_errors=[], events_suppressed=0)

    def evidence(self):
        return dict(renderer='fake')


class RenderContractTests(unittest.TestCase):
    def test_png(self):
        fb = bytearray(zs.FB_SIZE)
        fb[0] = 0x80          # (0, 0)
        fb[16 * 95 + 15] = 1  # (127, 95)
        for scale in (1, 4):
            width, height, rows = decode_png(zs.framebuffer_png(bytes(fb), scale))
            self.assertEqual((width, height), (128 * scale, 96 * scale))
            self.assertEqual(rows[0][0], 255)
            self.assertEqual(rows[-1][-1], 255)
            self.assertEqual(sum(v == 255 for row in rows for v in row), 2 * scale * scale)
        self.assertEqual(zs.lit_pixels(bytes(fb)), 2)
        for bad in ((bytes(10), 1), (bytes(fb), 0), (bytes(fb), 17)):
            with self.assertRaises(ValueError):
                zs.framebuffer_png(*bad)

    def test_ex1840_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ex1840.bin'
            path.write_bytes(bytes(10))
            with self.assertRaisesRegex(ValueError, 'length'):
                zs.load_ex1840(path)
            image = bytes(zs.EX_SIZE)
            path.write_bytes(image)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                zs.load_ex1840(path)
            member = image + binascii.crc_hqx(image, 0).to_bytes(2, 'big')
            path.write_bytes(member)
            with self.assertRaisesRegex(ValueError, 'member'):
                zs.load_ex1840(path)
            with patch.object(zs, 'EX_IMAGE_SHA', hashlib.sha256(image).hexdigest()), \
                    patch.object(zs, 'EX_MEMBER_SHA', hashlib.sha256(member).hexdigest()):
                self.assertEqual(zs.load_ex1840(path), image)
                path.write_bytes(member[:-1] + bytes([member[-1] ^ 1]))
                with self.assertRaisesRegex(ValueError, 'member'):
                    zs.load_ex1840(path)
                path.write_bytes(image)
                self.assertEqual(zs.load_ex1840(path), image)

    def test_missing_unicorn(self):
        original = builtins.__import__

        def no_unicorn(name, *args, **kwargs):
            if name == 'unicorn' or name.startswith('unicorn.'):
                raise ModuleNotFoundError('unicorn')
            return original(name, *args, **kwargs)
        image = bytes(zs.EX_SIZE)
        with patch.object(zs, 'EX_IMAGE_SHA', hashlib.sha256(image).hexdigest()), \
                patch('builtins.__import__', side_effect=no_unicorn):
            with self.assertRaises(ModuleNotFoundError):
                zs.Ex1840Renderer(image)

    def test_render_frames_contract(self):
        payload = synthetic_snapshot()
        frames = [zs.parse_wire(wire_for(payload), 7, 11), zs.parse_wire(wire()),
                  zs.parse_wire(wire(tag=1)), zs.parse_wire(wire(trailer=(0, 0)))]
        renderer = FakeRenderer()
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'render'
            summary = zs.render_frames(frames, renderer, out, scale=2)
            self.assertEqual((summary['frames'], summary['rendered'], summary['redraws']), (4, 2, 2))
            self.assertEqual(renderer.payloads, [payload, frames[1].payload])
            records = summary['records']
            self.assertEqual([r['rendered'] for r in records], [True, True, False, False])
            self.assertIn('tag 1', records[2]['reason'])
            self.assertEqual(records[3]['reason'], 'invalid frame')
            self.assertEqual((records[0]['observer_index'], records[0]['vtime_ns']), (7, 11))
            names = sorted(p.name for p in out.iterdir())
            self.assertEqual(names, ['shoulder-000-2x.png', 'shoulder-000.json', 'shoulder-000.png',
                                     'shoulder-001-2x.png', 'shoulder-001.json', 'shoulder-001.png',
                                     'shoulder-render.json'])
            self.assertEqual(decode_png((out / 'shoulder-000-2x.png').read_bytes())[:2], (256, 192))
            self.assertEqual(records[0]['lit_pixels'], 1)

    def test_frame_file_keeps_observer_metadata(self):
        frames = [zs.parse_wire(wire(), 5, 50), zs.parse_wire(wire(fill=2), 9, 90)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'frames.bin'
            zs.write_frames(frames, path)
            again = zs.read_frames(path)
            self.assertEqual([(f.index, f.vtime_ns) for f in again], [(5, 50), (9, 90)])
            path.write_bytes(wire(fill=3) + wire(fill=2))   # summary no longer matches
            self.assertEqual([f.index for f in zs.read_frames(path)], [0, 1])

    def test_private_path(self):
        self.assertEqual(zs.private_path(Path(tempfile.gettempdir()) / 'x'),
                         (Path(tempfile.gettempdir()) / 'x').resolve())
        if (zs.ROOT / '.git').exists():
            with self.assertRaisesRegex(ValueError, 'not ignored'):
                zs.private_path(zs.ROOT / 'docs' / 'shoulder-out')
            zs.private_path(zs.ROOT / '.local' / 'shoulder-out')


def unicorn_available():
    try:
        import unicorn  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(os.environ.get('Z72_EX1840') and unicorn_available(),
                     'set Z72_EX1840 to your decoded ex1840 image and install unicorn')
class Ex1840ReplayTests(unittest.TestCase):
    """Firmware-gated: the user's own ex1840 runs; only structure is checked."""

    def setUp(self):
        self.renderer = zs.Ex1840Renderer(zs.load_ex1840(os.environ['Z72_EX1840']))

    def test_change_driven_redraw(self):
        r = self.renderer
        payload = synthetic_snapshot()
        first = r.handle(payload)
        self.assertTrue(first['validator_ok'])
        self.assertEqual(first['validator_return'], 0x70)
        self.assertEqual(first['mcu_errors'], [])
        self.assertEqual((first['mode'], first['redraw'], first['composes'], first['flushes']), (0, True, 1, 1))
        fb = first['fb']
        self.assertGreater(zs.lit_pixels(fb), 500)
        for third in range(3):   # top, middle and bottom of the panel all draw
            self.assertGreater(zs.lit_pixels(fb[third * 0x200:(third + 1) * 0x200]), 50)
        again = r.handle(payload)
        self.assertEqual((again['compare_equal'], again['redraw'], again['composes']), (True, False, 0))
        self.assertTrue(again['fb'] == fb)
        changed = bytearray(payload)
        changed[0x11] = changed[0x11] % 9 + 1           # one validated, drawn digit field
        third = r.handle(bytes(changed))
        self.assertTrue(third['redraw'])
        self.assertTrue(third['fb'] != fb)
        # Signature/bin bytes are outside the 65 compared fields: stock ex1840
        # validates the frame but does not redraw, hence the planned compare patch.
        spare = bytearray(changed)
        spare[1:4] = b'HG\1'
        spare[0x26:0x2c] = bytes(range(0x11, 0x17))
        fourth = r.handle(bytes(spare))
        self.assertTrue(fourth['validator_ok'])
        self.assertEqual((fourth['redraw'], fourth['compare_equal']), (False, True))
        self.assertTrue(fourth['fb'] == third['fb'])

    def test_validator_rejects_out_of_range_field(self):
        bad = bytearray(synthetic_snapshot())
        bad[0x0c] = 9                                   # selector field allows 0..4
        result = self.renderer.handle(bytes(bad))
        self.assertFalse(result['validator_ok'])
        self.assertEqual(result['failed_field'], '0x0c')
        self.assertTrue(any(e.startswith('0x426a:0x0c') for e in result['mcu_errors']))

    def test_field_table_matches_offsets(self):
        offsets = self.renderer.field_offsets
        self.assertEqual(len(offsets), 65)
        self.assertTrue({0x01, 0x02, 0x03, 0x26, 0x2b}.isdisjoint(offsets))
        self.assertTrue({0x00, 0x08, 0x0a}.issubset(offsets))

    def test_render_frames_writes_pngs(self):
        with tempfile.TemporaryDirectory() as directory:
            frames = [zs.parse_wire(wire_for(synthetic_snapshot()))] * 2
            summary = zs.render_frames(frames, self.renderer, Path(directory), scale=4)
            self.assertEqual((summary['rendered'], summary['redraws'], summary['validator_failures']), (2, 1, 0))
            width, height, rows = decode_png((Path(directory) / 'shoulder-000-4x.png').read_bytes())
            self.assertEqual((width, height), (512, 384))
            self.assertTrue(any(v for row in rows for v in row))


if __name__ == '__main__':
    unittest.main()
