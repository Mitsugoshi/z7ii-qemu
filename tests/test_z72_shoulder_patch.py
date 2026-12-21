# SPDX-License-Identifier: GPL-2.0-or-later
"""Top-display milestone 3: synthetic frame builder, Thumb encoder, histogram
patch and the M4a trigger-off equivalence.

No firmware, capture or Nikon render is used or stored. Tests that execute
ex1840 run only when Z72_EX1840 names the user's own decoded ex1840 image (or
member) and Unicorn is installed; they check structure and equality against
stock or an independent Python reference, never committed pixel hashes.
"""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import z72_shoulder as zs
import z72_shoulder_inject as zi
import z72_shoulder_patch as zp

try:
    import capstone
except ImportError:
    capstone = None
try:
    import keystone
except ImportError:
    keystone = None
try:
    import unicorn  # noqa: F401
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False
EX1840 = os.environ.get('Z72_EX1840')
FIRMWARE = bool(EX1840) and HAVE_UNICORN


class ThumbEncoderTest(unittest.TestCase):
    def enc(self, text, origin=0x08054000):
        return zp.assemble(text, origin)[0].hex()

    def test_known_encodings(self):
        # Architecture encodings (ARMv7-M ARM), not firmware bytes.
        self.assertEqual(self.enc('push.w {r4-r8, lr}'), '2de9f041')
        self.assertEqual(self.enc('push {r4, r5, r6, r7, lr}'), 'f0b5')
        self.assertEqual(self.enc('pop {r4, pc}'), '10bd')
        self.assertEqual(self.enc('ldrb r2, [r1, #1]'), '4a78')
        self.assertEqual(self.enc('strb r0, [r4, r1]'), '6054')
        self.assertEqual(self.enc('cmp r2, #0x48'), '482a')
        self.assertEqual(self.enc('lsrs r2, r1'), 'ca40')
        self.assertEqual(self.enc('bx lr'), '7047')
        self.assertEqual(self.enc('mov r4, r0'), '0446')
        self.assertEqual(self.enc('nop'), '00bf')

    def test_branches(self):
        self.assertEqual(self.enc('b.w 0x08054000', 0x08054000), 'fff7febf')
        self.assertEqual(self.enc('bl 0x08054008', 0x08054000), '00f002f8')
        back = zp.assemble('x:\nnop\nbne x', 0x1000)[0]
        self.assertEqual(back[2:].hex(), 'fdd1')   # -6 bytes
        with self.assertRaises(ValueError):
            zp.assemble('beq 0x2000', 0x1000)
        with self.assertRaises(ValueError):
            zp.assemble('b.w 0x0a000000', 0x08000000)

    def test_errors(self):
        for bad in ('movs r8, #1', 'movs r0, #256', 'ldrb r0, [r1, #32]', 'frob r0',
                    'pop {r8, pc}', 'ldr r0, 0x08054002', 'x:\nx:\nnop', 'bl nowhere'):
            with self.assertRaises(ValueError, msg=bad):
                zp.assemble(bad, 0x08054000)

    def test_cave_layout(self):
        code, labels = zp.assemble(zp.cave_listing(), zp.CAVE)
        self.assertLessEqual(len(code), 0x200)
        self.assertEqual(labels['hist_compositor'], zp.CAVE)
        self.assertEqual(labels['compositor_objects'] % 4, 0)
        offsets = code[labels['bin_offsets'] - zp.CAVE:]
        self.assertEqual(tuple(offsets), zp.BIN_BYTES)
        literal = lambda name: int.from_bytes(code[labels[name] - zp.CAVE:][:4], 'little')
        self.assertEqual(literal('compositor_objects'), zs.OBJECT_TABLE)
        self.assertEqual(literal('compare_fields'), zs.FIELD_OFFSETS)

    @unittest.skipUnless(capstone, 'Capstone not installed')
    def test_capstone_round_trip(self):
        code, labels = zp.assemble(zp.cave_listing(), zp.CAVE)
        md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
        end = labels['compositor_objects'] - zp.CAVE
        decoded = list(md.disasm(code[:end], zp.CAVE))
        self.assertEqual(sum(i.size for i in decoded), end)
        text = {i.address: (i.mnemonic, i.op_str) for i in decoded}
        self.assertEqual(text[labels['stock_compositor']], ('push.w', '{r4, r5, r6, r7, r8, lr}'))
        self.assertEqual(text[labels['stock_compositor'] + 6], ('b.w', '#0x%x' % zp.COMPOSITOR_RESUME))
        self.assertEqual(text[labels['stock_compare'] + 4], ('b.w', '#0x%x' % zp.COMPARE_RESUME))

    @unittest.skipUnless(keystone, 'Keystone not installed')
    def test_keystone_agrees(self):
        ks = keystone.Ks(keystone.KS_ARCH_ARM, keystone.KS_MODE_THUMB)
        ours = zp.assemble(zp.cave_listing(), zp.CAVE)[0]
        theirs = bytes(ks.asm(zp.cave_listing(), zp.CAVE)[0])
        self.assertEqual(ours, theirs)


class HistogramModelTest(unittest.TestCase):
    def test_bins_round_trip(self):
        bins = [(i * 7) % 16 for i in range(64)]
        payload = zp.with_histogram(bytes([4]) + bytes(111), bins)
        self.assertTrue(zp.has_signature(payload))
        self.assertEqual(zp.unpack_bins(payload), bins)
        self.assertEqual(payload[0x26], bins[0] << 4 | bins[1])
        touched = {i for i in range(112) if payload[i]} - {0}
        self.assertLessEqual(touched, set(zp.SPARE_BYTES))
        self.assertFalse(zp.has_signature(zp.with_histogram(bytes(112), bins, page=2)))
        with self.assertRaises(ValueError):
            zp.pack_bins([16] + [0] * 63)

    def test_reference_page(self):
        stock = bytes(range(256)) * 6
        bins = [15] * 64
        page = zp.reference_page(stock, zp.with_histogram(bytes(112), bins))
        band = zp.BAND_ROWS * 16
        self.assertEqual(page[band:], stock[band:])
        self.assertEqual(page[zp.BASELINE_ROW * 16:band], b'\xff' * 16)
        top = zp.BASELINE_ROW - zp.bar_height(15)
        self.assertEqual(page[(top - 1) * 16:top * 16], bytes(16))
        self.assertEqual(page[top * 16:(top + 1) * 16], b'\xff' * 16)
        empty = zp.reference_page(stock, zp.with_histogram(bytes(112), [0] * 64))
        self.assertEqual(empty[:zp.BASELINE_ROW * 16], bytes(zp.BASELINE_ROW * 16))

    def test_equivalence_matrix(self):
        states = zp.equivalence_states(zi.field_values())
        self.assertGreaterEqual(len(states), 300)
        self.assertEqual({s[4] for s in states}, set(range(256)))
        for s in states:
            self.assertFalse(zp.has_signature(s))
            self.assertTrue(all(s[o] for o in zp.SPARE_BYTES))
            self.assertTrue(all(s[o] in zi.allowed(o) for o in zi.FIELDS))
        self.assertTrue(any(a == b for a, b in zip(states, states[1:])))


class InjectTest(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(len(zi.FIELDS), 65)
        self.assertEqual(len(zp.SPARE_BYTES), 44)
        blank = zi.blank_payload()
        self.assertEqual(blank[0], 4)
        self.assertEqual(blank[0x10], 255)
        self.assertTrue(all(blank[o] in zi.allowed(o) for o in zi.FIELDS))
        self.assertIn('0x5c   digit11_12  0..9,11..12,255', zi.describe_fields())

    def test_build_and_wire(self):
        spec = dict(frames=[dict(fields={'0x10': 3}, spare={'0x07': 9}, unvalidated={'0x04': 200}),
                            dict(histogram=dict(bins=[1] * 64), repeat=2),
                            dict(base='zero')])
        frames = zi.frames_from_spec(spec)
        self.assertEqual(len(frames), 4)
        self.assertTrue(all(f.valid and f.tag == 4 and f.length == 112 for f in frames))
        first, second = frames[0].payload, frames[1].payload
        self.assertEqual((first[0x10], first[0x07], first[0x04]), (3, 9, 200))
        self.assertEqual((second[0x10], second[0x07]), (3, 9))       # base previous
        self.assertTrue(zp.has_signature(second))
        self.assertEqual(frames[1].raw, frames[2].raw)
        self.assertEqual(frames[3].payload, bytes([4]) + bytes(111))
        self.assertEqual(sum(frames[0].raw) % 256, 255)

    def test_rejections(self):
        bad = [dict(fields={'0x10': 10}), dict(fields={'0x26': 1}), dict(spare={'0x04': 1}),
               dict(spare={'0x08': 1}), dict(spare={'0x0a': 1}), dict(spare={'0x10': 1}),
               dict(unvalidated={'0x07': 1}), dict(fields={'0x00': 5}), dict(fields={'0x05': 256}),
               dict(spare={'0x26': 1}, histogram={}), dict(base='previous'), dict(colour=1),
               dict(repeat=0)]
        for item in bad:
            with self.assertRaises(ValueError, msg=item):
                zi.frames_from_spec(item)
        frames = zi.frames_from_spec(dict(fields={'0x0c': 9}), allow_invalid=True)
        self.assertEqual(frames[0].payload[0x0c], 9)

    def test_demo_spec(self):
        frames = zi.frames_from_spec(zi.demo_spec())
        self.assertGreaterEqual(sum(zp.has_signature(f.payload) for f in frames), 5)
        self.assertFalse(zp.has_signature(frames[-1].payload))

    def test_cli_set_and_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'f.bin'
            run = subprocess.run([sys.executable, str(ROOT / 'tools/z72_shoulder.py'), '--set', '0x10=4',
                                  '--histogram', ','.join(['3'] * 64), '--frames', str(out)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            frames = zs.read_frames(out)
            self.assertEqual(len(frames), 1)
            self.assertTrue(frames[0].valid and zp.has_signature(frames[0].payload))
            self.assertTrue(json.loads(Path(str(out) + '.json').read_text())['frames'] == 1)
        run = subprocess.run([sys.executable, str(ROOT / 'tools/z72_shoulder.py'), '--patch', 'histogram',
                              '--demo', str(ROOT / 'docs/demo')], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse((ROOT / 'docs/demo').exists())
        run = subprocess.run([sys.executable, str(ROOT / 'tools/z72_shoulder.py'), '--patch', 'histogram',
                              '--equivalence', '10'], capture_output=True, text=True)
        self.assertIn('at least 300', run.stderr)

    def test_patched_image_refuses_tracked_path(self):
        class Fake:
            image, listing = b'x', 'nop'

            def evidence(self):
                return {}
        with self.assertRaises(ValueError):
            zs.write_patched_image(Fake(), ROOT / 'docs')


@unittest.skipUnless(FIRMWARE, 'set Z72_EX1840 to your ex1840 image and install Unicorn')
class FirmwarePatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = zs.load_ex1840(EX1840)
        cls.patch = zp.HistogramPatch(cls.image)

    def test_field_table_matches_checkers(self):
        r = zs.Ex1840Renderer(self.image)
        checkers = [int.from_bytes(r.uc.mem_read(zs.FIELD_CHECKERS + 4 * i, 4), 'little')
                    for i in range(zs.FIELD_COUNT)]
        self.assertEqual(set(r.field_offsets), set(zi.FIELDS))
        scratch = 0x20032000
        for offset, checker in zip(r.field_offsets, checkers):
            ok = []
            for value in range(256):
                state = bytearray(0x72)
                state[offset] = value
                r.uc.mem_write(scratch, bytes(state))
                if r.call(checker, scratch):
                    ok.append(value)
            self.assertEqual(tuple(ok), zi.allowed(offset), hex(offset))

    def test_patch_is_confined(self):
        self.assertEqual(self.patch.changes_outside(self.image), [])
        self.assertEqual([c['address'] for c in self.patch.changes], ['0x0802d198', '0x0802c328', '0x08054000'])
        tail = slice(0x60000, None)     # sector 7: version marker and footer
        self.assertEqual(self.patch.image[tail], self.image[tail])
        r = zs.Ex1840Renderer(self.image, patch=self.patch)   # startup + init-data hash still pass
        self.assertEqual(r.data_sha256, zs.INIT_SHA)
        self.assertEqual(r.evidence()['patch']['patched_image_sha256'], self.patch.sha256)

    def test_trigger_off_equivalence(self):
        states = zp.equivalence_states(zi.field_values(), 320)
        report = zp.equivalence(self.image, states, self.patch)
        self.assertGreaterEqual(report['states'], 300)
        self.assertEqual(report['byte4_values'], 256)
        self.assertTrue(report['spare_bytes_nonzero'])
        self.assertEqual(report['mismatches'], [])
        self.assertGreater(report['stock_redraws'], 200)
        self.assertEqual(report['stock_faults'], 0)
        self.assertEqual(report['states_compared'], report['states'])

    def test_null_glyph_descriptor_reads_flash_alias(self):
        # Digit codes 11/12 in 0x5B-0x5D can make the glyph lookup return 0;
        # the descriptor read then lands in the flash alias at 0x0.
        states = zp.equivalence_states(zi.field_values(), 320)
        aliased = zp.equivalence(self.image, states, self.patch)
        self.assertGreater(aliased['alias_read_states'], 0)
        bare = zp.equivalence(self.image, states, self.patch, flash_alias=False)
        self.assertGreater(bare['stock_faults'], 0)
        self.assertEqual(bare['alias_read_states'], 0)
        self.assertEqual(bare['states_compared'], bare['states'] - bare['stock_faults'])
        self.assertEqual(bare['mismatches'], [])

    def test_histogram_matches_reference(self):
        report = zp.histogram_check(self.image, zi.field_values(), 40, patch=self.patch)
        self.assertEqual(report['pages'], 40)
        for key in ('reference_mismatches', 'status_rows_mismatches', 'missed_redraws'):
            self.assertEqual(report[key], [], key)
        self.assertEqual(report['validator_failures'], 0)

    def test_redraw_sequence(self):
        stock = zs.Ex1840Renderer(self.image)
        patched = zs.Ex1840Renderer(self.image, patch=self.patch)
        base = bytes(zi.build_payload(dict(fields={'0x%02x' % k: v for k, v in zi.DEMO_STATUS.items()})))
        rng = random.Random(7)
        bins = [rng.randrange(16) for _ in range(64)]
        steps = [
            (base, True, True),
            (zp.with_histogram(base, bins), True, False),
            (zp.with_histogram(base, bins), False, False),
            (zp.with_histogram(base, bins[::-1]), True, False),
            (zp.with_histogram(base, bins[::-1], page=2), True, False),   # unknown page -> stock
            (bytes(base[:1]) + b'HG\x00' + bytes(base[4:]), False, False),
            (base, False, False),
        ]
        for number, (payload, patched_redraw, stock_redraw) in enumerate(steps):
            a, b = zp.run_pair(stock, patched, payload)
            self.assertEqual((b['redraw'], a['redraw']), (patched_redraw, stock_redraw), number)
            self.assertTrue(a['validator_ok'] and b['validator_ok'])
            if zp.has_signature(payload):
                self.assertEqual(b['fb'], zp.reference_page(a['fb'], payload), number)
            else:
                self.assertEqual(b['fb'], a['fb'], number)

    def test_demo_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = zi.render_demo(self.image, self.patch, Path(tmp) / 'demo', 1)
            self.assertTrue((Path(tmp) / 'demo/demo-sheet.png').read_bytes().startswith(b'\x89PNG'))
        records = summary['records']
        self.assertTrue(all(r['validator_ok'] for r in records))
        self.assertGreater(summary['patched_redraws'], summary['stock_redraws'])
        self.assertTrue(records[0]['equal_to_stock'] and records[-1]['equal_to_stock'])
        self.assertFalse(records[1]['equal_to_stock'])
        self.assertFalse(records[2]['patched_redraw'])


if __name__ == '__main__':
    unittest.main()
