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

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Boot:
    def __init__(self, master, output):
        self.output = output.resolve()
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
    args = parser.parse_args()
    if args.menu_cursor is not None and not args.menu_probe:
        parser.error('--menu-cursor requires --menu-probe')
    if args.output_services and not args.menu_probe:
        parser.error('--output-services requires --menu-probe')
    boot = Boot(args.master, args.output)
    try:
        if args.menu_probe:
            boot.menu_probe(output_services=args.output_services, menu_cursor=args.menu_cursor)
        else:
            boot.boot_to_gui()
    except Exception as error:
        boot.record(kind='failure', error_type=type(error).__name__, error=str(error),
                    incomplete_call=probe.ACTIVE_FIXTURE, registers=boot.remote.registers(),
                    milestone3=False)
        if args.menu_probe:
            boot.screenshot('menu-top-level-gui-blocked')
        raise
    finally:
        boot.close()


if __name__ == '__main__':
    main()
