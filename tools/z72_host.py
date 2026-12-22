# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the exact published r5 host and a module through an assisted native GUI.

The stock board guard remains intact. An explicitly hashed host overlay is
installed before execution; the host performs its own module CRC, allocation,
relocation and entry call. Read-only GDB filesystem entry shims expose only the
supplied Z72APP.BIN; no physical card or host filesystem is exposed to the guest.
Native service constructors and three app-ready bytes complete the diagnostic
bootstrap. This is not a natural power-on or second-EXPEED implementation.
"""
from pathlib import Path
import argparse
import binascii
import hashlib
import struct
from z72_boot import Boot
import probe

class Host(Boot):

    def __init__(self, master, output, host, module, shoulder_frames=None, shoulder_render=None, files=()):
        target = host.read_bytes()
        if hashlib.sha256(target).hexdigest() != '49d8526e6d3f872660ab408887ff62a51b4170aae650e24e5af4baf2ed4a8bc3':
            raise ValueError('Requires exact published C 1.70-r5 master')
        self.module = module.read_bytes()
        validate_module(self.module)
        # Extra read-only card files, e.g. a module CFG record: guest path -> bytes.
        self.card = {'B:\\Z72APP.BIN': self.module}
        for name, path in files:
            self.card[name.upper()] = Path(path).read_bytes()
        super().__init__(master, output, shoulder_frames=shoulder_frames, shoulder_render=shoulder_render)
        self.record(kind='module-identity', sha256=hashlib.sha256(self.module).hexdigest(), size=len(self.module))
        for name, data in self.card.items():
            if data is not self.module:
                self.record(kind='card-file', path=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        base = master.read_bytes() + bytes(len(target) - master.stat().st_size)
        ranges = []
        for off in range(0, len(target), 1024):
            data = target[off:off + 1024]
            if data == base[off:off + len(data)]:
                continue
            addr = 0x10020000 + off
            self.write(addr, data)
            assert self.remote.memory(addr, len(data)) == data
            ranges.append([hex(addr), len(data)])
        self.record(kind='host-overlay', sha256=hashlib.sha256(target).hexdigest(), ranges=ranges, code_patched=True)

    def write(self, address, data):
        for off in range(0, len(data), 1024):
            block = data[off:off + 1024]
            assert self.remote.command(f'M{address + off:x},{len(block):x}:' + block.hex()) == 'OK'

    def word(self, address):
        return struct.unpack('<I', self.remote.memory(address, 4))[0]

    def mount(self):
        self.slot = int(self.call('virtual storage descriptor', 0x1034fe30, bytes(16), [64, 0])['return_r0'], 16)
        self.files = {}
        # Entry breakpoints: slot lookup, readiness, descriptor init/open/read/
        # close, directory probe, write-open and the file-service path status
        # query (0x105bedc4, used by newer modules' settings init; the file
        # service task is not running). All other files are absent.
        self.fs = {0x10509394, 0x10495c1c, 0x104d3c00, 0x104d3c04, 0x104d3d82, 0x104d3c90, 0x104d3ef0, 0x105beb2a,
                   0x105bedc4}
        self.original_receive = self.remote.receive
        self.remote.receive = self.receive
        for pc in self.fs:
            assert self.remote.command(f'Z1,{pc:x},2') == 'OK'

    def cstr(self, address):
        return self.remote.memory(address, 256).split(b'\x00', 1)[0].decode('ascii', errors='replace')

    def receive(self):
        while True:
            packet = self.original_receive()
            if not packet.startswith('T') or 'thread:' not in packet:
                return packet
            thread = packet.split('thread:')[1].split(';')[0]
            self.remote.command('Hg' + thread)
            raw = bytearray.fromhex(self.remote.command('g'))
            r = list(struct.unpack_from('<17I', raw))
            pc = r[15]
            if pc not in self.fs:
                return packet
            result = 0
            detail = {}
            if pc == 0x10509394:
                result = self.slot if r[0] == 1 else 0
            elif pc == 0x10495c1c:
                self.write(r[2], struct.pack('<I', 1))
                self.write(r[3], struct.pack('<I', 1))
                result = 0x43a0080
            elif pc == 0x104d3c00:
                name = self.cstr(r[1])
                self.files[r[0]] = {'name': name, 'position': 0}
                self.write(r[0], bytes(40))
                result = r[0]
                detail['path'] = name
            elif pc == 0x104d3c04:
                f = self.files.get(r[0], {})
                detail['path'] = f.get('name')
                data = self.card.get(f.get('name', '').upper())
                valid = data is not None
                if valid:
                    f['data'] = data
                    self.write(r[0] + 24, struct.pack('<2I', len(data), 0))
                    f['position'] = 0
                result = 0x43a0080 if valid else 0x43a0081
            elif pc == 0x104d3d82:
                f = self.files[r[0]]
                kind, buffer, capacity = struct.unpack('<3I', self.remote.memory(r[1], 12))
                assert kind == 1 and capacity == r[2] and (capacity <= 0x10001)
                pos = f['position']
                data = f['data'][pos:pos + capacity]
                self.write(buffer, data)
                self.write(r[3], struct.pack('<I', len(data)))
                f['position'] += len(data)
                result = 0x43a0080
                detail.update(offset=pos, requested=capacity, actual=len(data))
            elif pc == 0x104d3c90:
                result = 0x43a0080
            elif pc == 0x105beb2a:
                result = 0xffffffff
            elif pc == 0x105bedc4:
                # Report the path as missing [I: status code inferred from the
                # module's FILE_MISSING constant]; never the invalid-name code.
                detail['path'] = self.cstr(r[0])
                result = 0x043a0084
            self.record(kind='virtual-fs', pc=hex(pc), **detail)
            r[0] = result
            r[15] = r[14] & ~1
            r[16] = r[16] & ~32 | (32 if r[14] & 1 else 0)
            struct.pack_into('<17I', raw, 0, *r)
            assert self.remote.command('G' + raw.hex()) == 'OK'
            self.remote.send('c')

    def load_host(self, polls=20):
        self.call('native card workers create dormant', 0x102c112e)
        desc = int(self.call('native shutter descriptor', 0x103d3dfe, bytes(16), [0x10028])['return_r0'], 16)
        self.call('native shutter worker create dormant', 0x10228cf6, bytes(16), [desc])
        self.call('native stream callback registration', 0x103f22d6, bytes(16), [0x103b9849])
        self.call('native shooting application registry', 0x1053cfa8)
        self.call('native playback workers create dormant', 0x1076eba4, bytes(16), [3])
        self.call('native mux worker create dormant', 0x104df884)
        self.call('native mux defaults', 0x104df8b2)
        self.call('native movie workers create dormant', 0x1075edf6)
        self.call('native file-notify callback registration', 0x102c1266, bytes(16), [0x103cd163])
        self.record(kind='module-prerequisites', slots={hex(a): hex(self.word(a)) for a in [0xb181d9fc, 0xb1821b30, 0xb1821b38, 0xb1821b5c, 0xb1821b80, 0xb1824f14, 0xb1864e0c, 0xb1888a9c, 0xb1821b34, 0xb2982114]})
        self.mount()
        # The assisted GUI bootstrap has not completed the AppC lifecycle.
        # Publish only its three readiness flags; module checks remain intact.
        for off, value in [(0, 1), (16, 3), (24, 2)]:
            self.write(0xb1811e40 + off, bytes([value]))
        self.record(kind='app-ready-fixture', source='GUI reached; remaining lifecycle flags supplied by diagnostic bootstrap')
        self.call('AUTOOP native initialization with r5 hook', 0x1044dfdc, bytes(16), [3])
        for i in range(polls):
            anchor = self.word(0xb18aedb8)
            if anchor:
                diag = list(struct.unpack('<36I', self.remote.memory(anchor + 48, 144)))
                self.record(kind='host-diagnostics', address=hex(anchor), words=diag)
                if diag[-1]:
                    return diag
            self.call('wait host worker', 0x103dc538, bytes(16), [100])
        raise RuntimeError('Host did not complete')

def validate_module(data):
    if len(data) < 64 or len(data) > 4 << 20:
        raise ValueError('Invalid module length')
    magic, version, target, size, image, bss, entry, count, crc, *reserved = struct.unpack_from('<4s15I', data)
    if magic != b'Z72M' or version != 1 or target != 0x1700072 or (size != len(data)) or (size != 64 + image + count * 4) or (image + bss > 12 << 20) or (entry & 1) or (entry >= image) or any(reserved):
        raise ValueError('Invalid C 1.70 master-module header')
    sealed = bytearray(data)
    sealed[32:36] = bytes(4)
    if binascii.crc32(sealed) != crc:
        raise ValueError('Module CRC mismatch')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--master', type=Path, required=True)
    parser.add_argument('--host', type=Path, required=True, help='decoded exact published r5 master, not a package')
    parser.add_argument('--module', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--file', nargs=2, action='append', default=[], metavar=('GUEST_PATH', 'HOST_PATH'),
                        help='expose another read-only card file, e.g. B:\\EXTENSIONS\\TDHIST.CFG')
    parser.add_argument('--host-polls', type=int, default=20, help='host-worker waits before giving up')
    parser.add_argument('--keys', nargs='*', default=['left', 'down', 'down', 'down', 'down', 'right'], choices=['left', 'right', 'up', 'down', 'ok', 'menu'])
    parser.add_argument('--shoulder-frames', type=Path, metavar='PATH',
                        help='capture channel-8 top-display SPI0 frames to PATH (see z72_boot.py)')
    parser.add_argument('--shoulder-render', type=Path, nargs='?', const=Path(__file__).resolve().parents[1]/'.local/z72/ex1840.bin',
                        metavar='EX1840', help='render captured frames to shoulder-NNN.png (see z72_boot.py)')
    args = parser.parse_args()
    boot = Host(args.master, args.output, args.host, args.module, shoulder_frames=args.shoulder_frames,
                shoulder_render=args.shoulder_render, files=args.file)
    try:
        boot.menu_input_probe([])
        diagnostics = boot.load_host(args.host_polls)
        print('HOST RESULT', diagnostics[-1], 'MODULE', diagnostics[-3], flush=True)
        if diagnostics[-1] != 11 or diagnostics[-3] != 0:
            raise RuntimeError('Host did not accept the module')
        boot.screenshot('after-load')
        for index, key in enumerate(args.keys):
            boot.key(key)
            boot.menu_cycle()
            boot.screenshot(f'key-{index + 1:02d}-{key}')
        boot.record(kind='host-result', loaded=True, second_expeed='unavailable', filesystem='read-only diagnostic bridge', lcd_scanout_verified=False)
    except Exception as error:
        boot.record(kind='failure', error=repr(error), incomplete_call=probe.ACTIVE_FIXTURE)
        raise
    finally:
        boot.close()
if __name__ == '__main__':
    main()
