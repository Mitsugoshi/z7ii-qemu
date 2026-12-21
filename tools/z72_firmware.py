# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate/decode local C 1.70 using the separate MIT reference checkout.

No encoding tables, firmware or extracted data are embedded in this project.
The reference module is executed in memory without writing to its checkout.
"""
import argparse
import binascii
import hashlib
import json
from pathlib import Path
import subprocess
import types

PACKAGE_SIZE = 48494024
PACKAGE_SHA = 'fc0e94f57500a1f0e287c6b9a036c81a5ffceccb8432a377d645b3fa35a19b6a'
MASTER_SIZE = 38239098
MASTER_SHA = '478caf02dba41fa9144c0c4b6e1a051dc556d40e51a79a308bdd1169efb9dbbe'
BASE = 0x10020000
# Companion (top-display/EX) MCU member ex1840_013000, version 01.30.00.
# The member ends in a big-endian CRC-16/XMODEM; CRC over the member is zero.
EX_MEMBER_SIZE = 0x80002
EX_MEMBER_SHA = 'cb10af00b9485567453d448020892836ea48637bd638f4cf7cc1c9777a128a9a'
EX_IMAGE_SHA = '1c1c0aed61b9f4abd145f076eefaff0777136c0f5c9db32592de287c3e907027'
EX_BASE = 0x08000000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(package, reference):
    raw = Path(package).read_bytes()
    if len(raw) != PACKAGE_SIZE or digest(raw) != PACKAGE_SHA:
        raise ValueError('Requires exact stock Z 7II C 1.70 package')
    source = Path(reference).resolve() / 'tools/build.py'
    code = source.read_bytes()
    module = types.ModuleType('z72_reference')
    module.__file__ = str(source)
    exec(compile(code, str(source), 'exec'), module.__dict__)
    body = b' ' * 32 + module.transform_payload(raw[64:])
    members = module.container_members(body)
    masters = [v for n, v in members if n.startswith(b'eg1840_mas_')]
    if len(masters) != 1:
        raise ValueError('Expected exactly one master member')
    master = masters[0]
    if (len(master) != MASTER_SIZE or digest(master) != MASTER_SHA or
            binascii.crc_hqx(master, 0)):
        raise ValueError('Master fingerprint or CRC mismatch')
    companions = [v for n, v in members if n.startswith(b'ex1840_')]
    if len(companions) != 1:
        raise ValueError('Expected exactly one ex1840 member')
    ex = companions[0]
    if (len(ex) != EX_MEMBER_SIZE or digest(ex) != EX_MEMBER_SHA or
            binascii.crc_hqx(ex, 0) or digest(ex[:-2]) != EX_IMAGE_SHA):
        raise ValueError('ex1840 fingerprint or CRC mismatch')
    report = dict(model='Nikon Z 7II', firmware='C 1.70', load_address=hex(BASE),
                  initial_pc=hex(BASE), package_sha256=digest(raw),
                  master_sha256=digest(master), master_size=len(master),
                  ex1840=dict(load_address=hex(EX_BASE), member_sha256=digest(ex),
                              image_sha256=digest(ex[:-2]), image_size=len(ex) - 2,
                              output='ex1840.bin (member without CRC trailer)'),
                  reference_build_sha256=digest(code),
                  reference_commit=subprocess.check_output(
                      ['git', '-C', str(source.parents[1]), 'rev-parse', 'HEAD'],
                      text=True).strip(),
                  container_crc_valid=True, all_member_crcs_valid=True,
                  members=[dict(name=n.rstrip(b'\0').decode('ascii'), size=len(v),
                                sha256=digest(v)) for n, v in members],
                  second_expeed='absent', camera_verified=False)
    return master, ex[:-2], report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package', required=True, type=Path)
    p.add_argument('--reference', required=True, type=Path)
    p.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parents[1]/'.local/z72')
    a = p.parse_args()
    master, ex, report = decode(a.package, a.reference)
    a.output_dir.mkdir(parents=True, exist_ok=True)
    (a.output_dir/'master.bin').write_bytes(master)
    (a.output_dir/'ex1840.bin').write_bytes(ex)
    (a.output_dir/'decode.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
