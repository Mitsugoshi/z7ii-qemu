# SPDX-License-Identifier: GPL-2.0-or-later
"""Run an unmodified reference builder with Zig's bundled LLVM on Windows.

Only executable resolution changes. Clang compilation and lld linking use the
builder's arguments; llvm-objcopy is supplied explicitly. An ELF32 symbol reader
provides the text-symbol nm output used by the host builder. Output hashes must
still match the published release. Run once per immutable reference snapshot.
No source checkout is modified and no camera/card action is performed.
"""
import runpy, subprocess, sys, struct, os
from pathlib import Path
import argparse
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--zig', type=Path, required=True)
parser.add_argument('--objcopy', type=Path, required=True)
parser.add_argument('script', type=Path)
parser.add_argument('arguments', nargs=argparse.REMAINDER)
options = parser.parse_args()
zig = options.zig.resolve()
objcopy = options.objcopy.resolve()
run = subprocess.run
check_output = subprocess.check_output

def llvm(args, *a, **kw):
    name = str(args[0])
    if name in ('clang', 'ld.lld.exe', 'ld.lld'):
        args = [str(zig), 'clang' if name == 'clang' else 'ld.lld', *args[1:]]
        if name == 'clang':
            args += ['-isystem', str(zig.parent / 'lib/include')]
    elif name == 'llvm-objcopy':
        args = [str(objcopy), *args[1:]]
    result = run(args, *a, **kw)
    return result

def nm(args, *a, **kw):
    if str(args[0]) != 'llvm-nm':
        return check_output(args, *a, **kw)
    data = Path(args[-1]).read_bytes()
    assert data[:7] == b'\x7fELF\x01\x01\x01'
    shoff = struct.unpack_from('<I', data, 32)[0]
    shsize, count = struct.unpack_from('<HH', data, 46)
    sections = [struct.unpack_from('<10I', data, shoff + i * shsize) for i in range(count)]
    lines = []
    for section in sections:
        if section[1] != 2:
            continue
        strings = sections[section[6]]
        names = data[strings[4]:strings[4] + strings[5]]
        for off in range(section[4], section[4] + section[5], 16):
            name, value, _, info, _, index = struct.unpack_from('<IIIBBH', data, off)
            if not name or not 0 < index < len(sections):
                continue
            label = names[name:].split(b'\x00', 1)[0].decode()
            if sections[index][2] & 4:
                lines.append(f'{value:08x} ' + ('T' if info >> 4 else 't') + ' ' + label)
    result = '\n'.join(lines) + '\n'
    return result if kw.get('text') else result.encode()
subprocess.run = llvm
subprocess.check_output = nm
script = options.script.resolve()
sys.argv = [str(script), *options.arguments]
sys.path.insert(0, str(script.parent))
sys.path.insert(0, str(script.parent / 'extensions'))
runpy.run_path(str(script), run_name='__main__')
