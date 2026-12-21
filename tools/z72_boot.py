# SPDX-License-Identifier: GPL-2.0-or-later
"""Private C 1.70 assisted-boot evidence. No firmware instructions are patched.

Startup services are called explicitly through GDB. This is a diagnostic
bootstrap, not natural power-on or second-EXPEED emulation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import time

import probe
from rsp import Remote
from z72_firmware import MASTER_SHA, MASTER_SIZE
import z72_shoulder
from z72_shoulder import private_path

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Boot:
    def __init__(self, master, output, shoulder_frames=None, shoulder_render=None):
        # Passive top-display capture needs the diagnostic EX MCU test peer:
        # without a peer MAIN sends no SPI0 traffic at all.
        self.output = private_path(output)
        if shoulder_render and not shoulder_frames:
            shoulder_frames = self.output/'shoulder-frames.bin'
        self.shoulder_frames = private_path(shoulder_frames) if shoulder_frames else None
        # Validate ex1840 and Unicorn before booting, not after a long run.
        self.shoulder_renderer = (z72_shoulder.Ex1840Renderer(z72_shoulder.load_ex1840(shoulder_render))
                                  if shoulder_render else None)
        self.output.mkdir(parents=True, exist_ok=False)
        self.events = []
        self.remote = self.process = None
        self.packet = None
        raw = master.read_bytes()
        if len(raw) != MASTER_SIZE or hashlib.sha256(raw).hexdigest() != MASTER_SHA:
            raise ValueError('Requires exact original C 1.70 master')
        manifest = json.loads((ROOT/'.local/build-manifest.json').read_text())
        for name, sha in manifest['sources'].items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest() != sha:
                raise ValueError('Source changed: rebuild before booting')
        if hashlib.sha256(Path(manifest['binary']).read_bytes()).hexdigest() != manifest['binary_sha256']:
            raise ValueError('QEMU changed since build')
        self.record(kind='identity', build=manifest, firmware_sha256=MASTER_SHA,
                    assisted=True, code_patched=False, second_expeed='absent')
        env = dict(os.environ, Z7_MMIO_QUIET='1')
        if self.shoulder_frames:
            env.update(Z7_SHOULDER_OBSERVE='1', Z7_EXMCU_TEST_DEVICE='1')
            self.record(kind='shoulder_capture', observer='passive SPI0', peer='diagnostic EX MCU test device',
                        frames=str(self.shoulder_frames))
        if manifest.get('native_runtime_path'):
            env['PATH'] = manifest['native_runtime_path']+os.pathsep+env['PATH']
        port = free_port()
        qmp_port = free_port()
        self.console = (self.output/'qemu.log').open('wb')
        command = [manifest['binary'], '-M', 'nikon-z7ii-boot', '-bios', str(master.resolve()),
                   '-display', 'none', '-serial', 'none', '-monitor', 'none', '-S',
                   '-gdb', f'tcp:127.0.0.1:{port}',
                   '-qmp', f'tcp:127.0.0.1:{qmp_port},server=on,wait=off',
                   '-icount', 'shift=6,align=off,sleep=off']
        self.process = subprocess.Popen(command, env=env, stdout=self.console,
                                        stderr=subprocess.STDOUT)
        self.remote = Remote(port)
        self.remote.command('qSupported:xmlRegisters=arm')
        self.remote.command('qXfer:features:read:target.xml:0,fff')
        self.remote.command('Hg1')
        self.remote.command('?')
        from interactive import QMP
        self.monitor = QMP(qmp_port)
        # Stop before the firmware exception logger. Never continue a failed fixture.
        for address in (0x10100004, 0x1010000c, 0x10100010):
            assert self.remote.command(f'Z1,{address:x},4') == 'OK'

    def record(self, **event):
        self.events.append(event)
        (self.output/'evidence.json').write_text(json.dumps(self.events, indent=2)+'\n')

    def run_to(self, address, timeout=30):
        r = self.remote
        assert r.command(f'Z1,{address:x},2') == 'OK'
        r.send('c')
        r.sock.settimeout(timeout)
        try:
            packet = r.receive()
        except TimeoutError:
            r.sock.sendall(b'\x03')
            r.sock.settimeout(5)
            packet = r.receive()
            self.record(kind='timeout', expected=hex(address), packet=packet,
                        registers=r.registers())
            raise TimeoutError(f'Guest did not reach {address:#x}')
        if 'thread:' not in packet:
            raise RuntimeError('Guest exited: '+packet)
        r.command('Hg'+packet.split('thread:')[1].split(';')[0])
        regs = r.registers()
        r.command(f'z1,{address:x},2')
        if int(regs['r15'], 16) != address:
            raise RuntimeError(f'Unexpected PC {regs["r15"]}, expected {address:#x}')
        self.packet = packet
        self.record(kind='breakpoint', address=hex(address), packet=packet, registers=regs)
        print('Reached', hex(address), flush=True)

    def call(self, name, address, payload=bytes(16), arguments=()):
        self.remote.sock.settimeout(20)
        try:
            result = probe.call_fixture(self.remote, self.packet, address, payload, arguments)
        except TimeoutError:
            self.pause()
            raise
        self.packet = 'T05thread:'+result['return_cpu']+';'
        self.record(kind='native_call', name=name, result=result)
        print(name, result['return_r0'], flush=True)
        return result

    def boot_to_gui(self, display_services=False):
        self.run_to(0x1020018c)
        self.call('image pool allocator', 0x10306fb0, bytes(12), [('scratch', 0)])
        self.call('power report initialization', 0x103f96da, bytes(128),
                  [0x43090010, ('scratch', 0)])
        report = bytes.fromhex('000100000200000000000000000000000000000002000000000000000000000000000000')
        self.call('system report', 0x10204e30, report, [0x03040002, ('scratch', 0)])
        power = bytearray(self.remote.memory(0xb1f7a720, 0x34))
        power[1] |= 2
        self.call('power switch on', 0x1038b804, bytes(power), [('scratch', 0)])
        self.call('application startup message', 0x1020d590, bytes(8), [0xb1818bd0, 0])
        if display_services:
            self.call('graphics worker create', 0x1054bdea)
            self.call('graphics worker defaults', 0x1054be34)
            self.call('graphics object callbacks', 0x10484796)
            self.call('graphics worker resume', 0x1054be4c)
        else:
            self.call('graphics context allocation', 0x10569946)
            self.call('graphics context reset', 0x10569a06)
        self.call('graphics palette allocation', 0x1068cec4)
        if display_services:
            self.call('AppC shared event', 0x10634034)
            self.call('GuiMnu shared event', 0x10634056)
            self.call('display shared event', 0x10634072)
            self.call('display task create', 0x1065385c)
            self.call('display defaults', 0x106538b6)
            self.call('display task resume', 0x106538e8)
        self.call('AppC task create', 0x104377b8)
        self.call('AppC task resume', 0x104377e0)
        self.call('AppC task start event', 0x103fabb2, bytes(16), [0xb181d8a4, 0])
        self.run_to(0x10634ac2)
        self.record(kind='milestone', reached=2, scope='native AppC task enters GUI initialization',
                    gui_rendered=False, screenshot=None, camera_verified=False)

    def pause(self):
        """Interrupt the owned guest after a timed-out fixture; do not resume it."""
        self.remote.sock.sendall(b'\x03')
        self.remote.sock.settimeout(5)
        packet = self.remote.receive()
        if 'thread:' in packet:
            self.remote.command('Hg'+packet.split('thread:')[1].split(';')[0])
            self.packet = packet
        self.record(kind='interrupted', packet=packet, registers=self.remote.registers())

    def key(self, name):
        # C 1.70 AO descriptor table 1092c570, 16-byte stride. The decoder
        # publishes press/release records itself. Return != GUI navigation proof.
        index = {'right': 34, 'left': 35, 'up': 36, 'down': 37,
                 'menu': 67, 'ok': 74}[name]
        values = [0]*8
        values[index//32] = 1 << (index % 32)
        values[4] = 10
        return self.call('AO key '+name, 0x10766e62, struct.pack('<8I', *values),
                         [('scratch', 0), 5, ('scratch', 20)])

    def virtual_panel(self):
        """Diagnostic replacement for missing factory NVM record 0x18.

        Only the native record signature is copied from the verified guest.
        All configuration fields are zero. This exercises command submission;
        it does not supply validated panel geometry, timing or calibration.
        """
        result = self.call('virtual panel allocation', 0x1034fe30,
                           bytes(16), [0x500, 0])
        address = int(result['return_r0'], 16)
        if not 0xb1800000 <= address <= 0xbc400000 - 0x500:
            raise RuntimeError('Panel allocation outside master RAM')
        data = self.remote.memory(0x107a2b8e, 16) + bytes(0x4f0)
        assert self.remote.command(f'M{address:x},500:'+data.hex()) == 'OK'
        self.record(kind='virtual_panel', address=hex(address), size=0x500,
                    signature='copied from verified guest at runtime',
                    fields='zero', factory_nvm=False, timings_verified=False)
        self.call('install diagnostic panel record', 0x104d7376,
                  struct.pack('<4I', address, 0, 0, 0), [('scratch', 0), 0])

    def menu_cycle(self):
        """Run the actual menu task, rather than sleeping in its saved context."""
        r = self.remote
        if int(r.registers()['r15'], 16) == 0x1044e5b4:
            thread = self.packet.split('thread:')[1].split(';')[0]
            assert r.command('Hc'+thread) == 'OK'
            r.send('s')
            packet = r.receive()
            assert r.command('Hc-1') == 'OK'
            if 'thread:' not in packet:
                raise RuntimeError('Guest exited during menu step: '+packet)
            r.command('Hg'+packet.split('thread:')[1].split(';')[0])
            self.packet = packet
            pc = int(r.registers()['r15'], 16)
            if pc in (0x10100004, 0x1010000c, 0x10100010):
                raise RuntimeError('Guest exception during menu step')
        self.run_to(0x1044e5b4)
        self.record(kind='menu_cycle',
                    state=self.remote.memory(0xb1824f0c, 4).hex(),
                    input_ring=self.remote.memory(0xb181d308, 8).hex())

    def menu_input_probe(self, keys):
        """WIP assisted task/input bootstrap; not natural boot or LCD proof.

        No cursor properties or menu row addresses are written. AO publishes
        press/release packets and Nikon's running menu task handles navigation.
        Opening the first menu still uses a separate native diagnostic call.
        """
        self.boot_to_gui(display_services=True)
        self.run_to(0x10437a7e)
        for name, address in [('GUI event worker create', 0x1042b80c),
                              ('GUI event worker defaults', 0x1042b822),
                              ('GUI event worker resume', 0x1042b832)]:
            self.call(name, address, bytes(16), [3])
        self.call('output control create', 0x1075b76c, bytes(16), [2])
        self.call('output control defaults', 0x1075b7ca, bytes(16), [2])
        self.virtual_panel()
        # This constructor owns the event waited on by the output-layer path.
        self.call('GUI output layer create', 0x105784c8)
        self.call('GUI output layer defaults', 0x105785e8)
        self.call('GUI output layer resume', 0x1057862c)
        self.call('output control resume', 0x1075b7f6, bytes(16), [2])
        self.call('GUI event translation defaults', 0x104bf1aa)
        self.call('GUI timer defaults', 0x10633e58)
        self.call('GUI page stack', 0x1063c1b8)
        # AppC and GuiMnu share an event channel. Finish AppC before starting
        # GuiMnu, so it cannot consume the menu's queued key packets.
        self.call('AppC leave request', 0x10437aa8)
        self.call('settle leave request', 0x103dc538, bytes(16), [1000])
        self.call('GuiMnu resources', 0x1044e32a)
        self.call('GuiMnu create', 0x1044e304)
        self.call('GuiMnu resume', 0x1044e35c)
        self.call('GuiMnu start', 0x103fabb2, bytes(16), [0xb1824ea0, 0])
        self.run_to(0x1044e584)
        self.call('diagnostic native menu open', 0x1044eca8, bytes(16), [0])
        self.call('menu display mode request', 0x10652dc2, bytes(16), [1, 3])
        self.call('input ring create', 0x1053a9e4)
        self.call('input translation defaults', 0x1053aa20)
        self.call('diagnostic GUI input callback', 0x1038b7c2,
                  bytes(16), [0x1044e5cf, 0])
        for name, address in [('input worker create', 0x10201768),
                              ('input worker defaults', 0x1020179c),
                              ('input worker resume', 0x102017c4)]:
            self.call(name, address, bytes(16), [1])
        self.call('input callback enable', 0x1038b7fc)
        # The original boot power packet predates input-worker creation. AO
        # preserves the live worker's state, so republish power before keys.
        power = bytearray(self.remote.memory(0xb1f7a720, 0x34))
        power[1] |= 2
        self.call('live input power on', 0x1038b804, bytes(power), [('scratch', 0)])
        self.call('settle input publisher', 0x103dc538, bytes(16), [1000])
        self.screenshot('menu-top-level')
        for number, key in enumerate(keys, 1):
            self.key(key)
            self.menu_cycle()
            self.screenshot(f'key-{number:02d}-{key}')
        self.record(kind='scope', milestone3=False, cursor_override=False,
                    first_menu_open='native diagnostic call',
                    input='native AO press/release plus GUI callback bridge',
                    lcd_scanout_verified=False, camera_verified=False)

    def menu_probe(self, output_services=False, menu_cursor=None):
        """WIP: native menu rendering; currently blocks before verified scanout/input."""
        self.boot_to_gui(display_services=True)
        self.run_to(0x10437a7e)
        for name, address in [('GUI event worker create', 0x1042b80c),
                              ('GUI event worker defaults', 0x1042b822),
                              ('GUI event worker resume', 0x1042b832)]:
            self.call(name, address, bytes(16), [3])
        if output_services:
            for name, address in [('output control create', 0x1075b76c),
                                  ('output control defaults', 0x1075b7ca),
                                  ('output control resume', 0x1075b7f6)]:
                self.call(name, address, bytes(16), [2])
        self.call('GuiMnu resource registration', 0x1044e32a)
        self.call('GuiMnu create', 0x1044e304)
        self.call('GuiMnu resume', 0x1044e35c)
        self.call('GuiMnu start', 0x103fabb2, bytes(16), [0xb1824ea0, 0])
        self.run_to(0x1044e584)
        self.call('settle before input', 0x103dc538, bytes(16), [1000])
        self.key('menu')
        self.call('settle after input', 0x103dc538, bytes(16), [1000])
        self.record(kind='scope', native_menu_request=True,
                    ao_navigation_verified=False, lcd_scanout_verified=False,
                    milestone3=False)
        # MENU does not yet open the page through the incomplete application
        # lifecycle. This separate native request is explicit diagnostic HLE.
        if menu_cursor is not None:
            self.call('diagnostic saved menu cursor', 0x1063c7e0, bytes(16), [0x3b07, menu_cursor])
        self.call('diagnostic native menu open', 0x1044eca8, bytes(16), [0])
        self.record(kind='menu_open_returned', registers=self.remote.registers())
        self.screenshot('menu-top-level-gui')

    def shoulder_resync(self, modes):
        """Diagnostic native call: MAIN's EX model update API with a mode.

        0x107397ce forwards (flags, mode) to the EX model service method
        0x1052eb8a, the same path MAIN's EX link state machine calls with
        flags 1 at link-up. The top-display model (0x1077e90e) marks itself
        dirty only when the mode differs from the stored one, so each mode
        change sends one tag-4 frame and a repeated mode sends nothing.
        This is HLE of a native caller, not a modeled camera event.
        """
        for mode in modes:
            before = len(self.shoulder_frames_so_far())
            self.call(f'EX model update mode {mode}', 0x107397ce | 1, bytes(16), [1, mode])
            self.call('settle EX send', 0x103dc538, bytes(16), [200])
            after = len(self.shoulder_frames_so_far())
            self.record(kind='shoulder_resync', mode=mode, frames_before=before, frames_after=after,
                        native_entry='0x107397ce', diagnostic_call=True)
            print('Shoulder resync mode', mode, 'frames', before, '->', after, flush=True)

    def close(self):
        if getattr(self, 'monitor', None):
            self.monitor.close()
        if self.remote:
            self.remote.sock.close()
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.console.close()
        if self.shoulder_frames:
            self.shoulder_summary()
        if self.shoulder_renderer:
            self.shoulder_render()

    def shoulder_frames_so_far(self):
        self.console.flush()
        return z72_shoulder.read_log(self.output/'qemu.log')[0]

    def shoulder_summary(self):
        frames, rejected = z72_shoulder.read_log(self.output/'qemu.log')
        summary = z72_shoulder.write_frames(frames, self.shoulder_frames)
        self.record(kind='shoulder_frames', path=str(self.shoulder_frames), frames=summary['frames'],
                    valid=summary['valid'], tags=summary['tags'],
                    distinct_payloads=summary['distinct_payloads'], rejected_lines=rejected)
        print('Shoulder frames', summary['frames'], 'valid', summary['valid'], 'tags', summary['tags'],
              '->', self.shoulder_frames, flush=True)

    def shoulder_render(self):
        """Replay the captured frames through the original ex1840 handler.

        PNGs land in the run directory next to the GPU screenshots."""
        summary = z72_shoulder.render_frames(z72_shoulder.read_frames(self.shoulder_frames),
                                             self.shoulder_renderer, self.output)
        self.record(kind='shoulder_render', renderer=summary['evidence'], rendered=summary['rendered'],
                    redraws=summary['redraws'], validator_failures=summary['validator_failures'],
                    report=str(self.output/'shoulder-render.json'),
                    view='original ex1840 function replay; panel transfer and camera unverified')
        print('Shoulder PNGs', summary['rendered'], 'redraws', summary['redraws'], '->', self.output, flush=True)

    def screenshot(self, name):
        from interactive import ppm_png
        ppm = self.output/(name+'.ppm')
        self.monitor.command('screendump', {'filename': str(ppm)})
        png, pixels = ppm_png(ppm.read_bytes())
        path = self.output/(name+'.png')
        path.write_bytes(png)
        self.record(kind='screenshot', path=str(path),
                    sha256=hashlib.sha256(png).hexdigest(), nonzero_bytes=sum(x != 0 for x in pixels),
                    view='native GPU GUI surface; LCD scanout unverified')
        return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--master', type=Path, default=ROOT/'.local/z72/master.bin')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--menu-probe', action='store_true', help='WIP native-menu diagnostic; expected to stop at a blocker')
    parser.add_argument('--output-services', action='store_true', help='also initialize native output-control workers (requires --menu-probe)')
    parser.add_argument('--menu-cursor', type=int, choices=range(7), help='diagnostic saved tab selection, not key navigation (requires --menu-probe)')
    parser.add_argument('--menu-input-probe', action='store_true',
                        help='WIP native navigation with diagnostic zero-field panel record')
    parser.add_argument('--shoulder-frames', type=Path, metavar='PATH',
                        help='enable the passive top-display observer and EX MCU test peer; '
                             'write every channel-8 SPI0 frame MAIN sends to PATH (+ PATH.json)')
    parser.add_argument('--shoulder-render', type=Path, nargs='?', const=ROOT/'.local/z72/ex1840.bin',
                        metavar='EX1840',
                        help='render captured top-display frames with the original ex1840 code (Unicorn) '
                             'into the output directory as shoulder-NNN.png; EX1840 defaults to '
                             '.local/z72/ex1840.bin from z72_firmware.py; implies capture')
    parser.add_argument('--shoulder-resync', type=int, nargs='+', metavar='MODE', choices=range(8),
                        help='after boot/keys, call the native EX model update with each mode 0..7 '
                             '(diagnostic; requires --shoulder-frames)')
    parser.add_argument('--keys', nargs='+',
                        choices=['menu', 'left', 'right', 'up', 'down', 'ok'],
                        help='AO press/release sequence (requires --menu-input-probe)')
    args = parser.parse_args()
    if args.menu_cursor is not None and not args.menu_probe:
        parser.error('--menu-cursor requires --menu-probe')
    if args.output_services and not args.menu_probe:
        parser.error('--output-services requires --menu-probe')
    if args.menu_input_probe and (args.menu_probe or args.menu_cursor is not None):
        parser.error('--menu-input-probe is separate from --menu-probe/--menu-cursor')
    if args.keys and not args.menu_input_probe:
        parser.error('--keys requires --menu-input-probe')
    if args.shoulder_resync and not (args.shoulder_frames or args.shoulder_render):
        parser.error('--shoulder-resync requires --shoulder-frames or --shoulder-render')
    boot = Boot(args.master, args.output, shoulder_frames=args.shoulder_frames,
                shoulder_render=args.shoulder_render)
    try:
        if args.menu_input_probe:
            boot.menu_input_probe(args.keys or [])
        elif args.menu_probe:
            boot.menu_probe(output_services=args.output_services, menu_cursor=args.menu_cursor)
        else:
            boot.boot_to_gui()
        if args.shoulder_resync:
            boot.shoulder_resync(args.shoulder_resync)
    except Exception as error:
        boot.record(kind='failure', error_type=type(error).__name__, error=str(error),
                    incomplete_call=probe.ACTIVE_FIXTURE, registers=boot.remote.registers(),
                    milestone3=False)
        if args.menu_probe or args.menu_input_probe:
            boot.screenshot('menu-top-level-gui-blocked')
        raise
    finally:
        boot.close()


if __name__ == '__main__':
    main()
