# SPDX-License-Identifier: GPL-2.0-or-later
"""Fast paused-guest load check; no guest boot, GUI or camera validation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

from rsp import Remote
from z72_firmware import BASE, MASTER_SIZE, MASTER_SHA


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--master', type=Path, required=True)
    a = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root/'.local/build-manifest.json').read_text())
    binary = Path(manifest['binary'])
    if hashlib.sha256(binary.read_bytes()).hexdigest() != manifest['binary_sha256']:
        raise ValueError('Binary changed since build')
    for name, sha in manifest['sources'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest() != sha:
            raise ValueError('Overlay changed; rebuild before checking')
    environment = dict(os.environ)
    if manifest.get('native_runtime_path'):
        environment['PATH'] = manifest['native_runtime_path'] + os.pathsep + environment['PATH']
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    log = root/'.local/z72/load.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    invalid = log.parent/'invalid-master.bin'
    invalid.write_bytes(b'firmware guard negative check\n')
    rejected = subprocess.run(
        [str(binary), '-M', 'nikon-z7ii', '-bios', str(invalid),
         '-display', 'none', '-serial', 'none', '-monitor', 'none'],
        capture_output=True, env=environment, timeout=10)
    if rejected.returncode == 0 or b'exact C 1.70 master' not in rejected.stderr:
        raise ValueError('Invalid firmware was not rejected by board guard')
    command = [str(binary), '-M', 'nikon-z7ii', '-bios', str(a.master.resolve()),
               '-display', 'none', '-serial', 'none', '-monitor', 'none',
               '-S', '-gdb', f'tcp:127.0.0.1:{port}']
    with log.open('wb') as output:
        process = subprocess.Popen(command, stdout=output, stderr=output, env=environment)
        remote = None
        try:
            remote = Remote(port)
            if remote.command('Hg1') != 'OK':
                raise ValueError('Cannot select master core0')
            registers = remote.registers()
            if int(registers['r15'], 16) != BASE:
                raise ValueError(f'Incorrect reset PC: {registers}')
            # Full image readback includes the final CRC and bytes above the
            # original Z7 board ROM limit (32 MiB).
            loaded = remote.memory(BASE, MASTER_SIZE)
            sha = hashlib.sha256(loaded).hexdigest()
            if sha != MASTER_SHA:
                raise ValueError('Guest ROM readback differs from stock master')
            threads = remote.command('qfThreadInfo')
            report = dict(milestone=1, load_address=hex(BASE),
                          reset_pc=registers['r15'], readback_size=len(loaded),
                          readback_sha256=sha, qemu_sha256=manifest['binary_sha256'],
                          threads=threads, second_expeed='absent',
                          master_core1='powered-off', guest_executed=False,
                          invalid_firmware_rejected=True,
                          gui_verified=False, screenshot=None, camera_verified=False)
            (log.parent/'load-check.json').write_text(json.dumps(report, indent=2)+'\n')
            print(json.dumps(report, indent=2))
        finally:
            if remote:
                remote.sock.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    main()
