# Independent Z 7II C 1.70 port

Milestone 2 now reaches native GUI initializer `0x10634ac2` in AppC's own
RTOS task using `tools/z72_boot.py`. See HANDOFF.md for the exact assistance
and private evidence. The load-only machine remains available; statements below
about absent boot support describe the original milestone-1 checkpoint.

This standalone GPL-2.0-or-later repository starts from the tracked WonderLantern
z7-qemu snapshot in WonderLanternZ7 commit
`3ec8ec61c3924134f8a088b9dc27750004de522d`. The retained Z7 board, renderer,
tests and documentation describe the original Z7 baseline. They do not establish
Z 7II boot or rendering support. This is independent modified work.

The separate `nikon-z7ii` machine currently loads the exact stock C 1.70 master
at `0x10020000`, with a 48 MiB ROM window. The image is 38,239,098 bytes,
including its two-byte CRC, SHA-256
`478caf02dba41fa9144c0c4b6e1a051dc556d40e51a79a308bdd1169efb9dbbe`.
The package must be 48,494,024 bytes, SHA-256
`fc0e94f57500a1f0e287c6b9a036c81a5ffceccb8432a377d645b3fa35a19b6a`.
The former Z7 ROM window is too small for this image.

## Decode and load check

On this laptop, use the native MSYS2 toolchain from the root lab setup. No WSL
installation is required. From this repository in PowerShell:

```powershell
python tools/build.py --archive <downloads>/qemu-10.2.4.tar.xz --msys-root <local-path> --jobs 4
python tools/z72_firmware.py --package <firmware-dir>/Z7_2_0170.bin --reference <local-path>
python tools/z72_load_check.py --master .local/z72/master.bin
```

The decoder executes the separate MIT checkout's `tools/build.py` in memory,
without copying its encoding tables or writing to that checkout. It checks the
package fingerprint, directory boundaries, every member CRC, trailer CRC, and
master fingerprint. Firmware and decoded data remain in ignored local paths.
The reference commit and actual build-script hash are recorded in decode.json;
the script hash matters because another job may have uncommitted reference edits.

The native board independently checks the master length/hash before loading.
The paused-guest check verifies CPU0 reset PC and reads the entire image back
through GDB, including the image tail above 32 MiB. It does not continue execution.
Evidence is `.local/z72/decode.json`, `load-check.json`, and `load.log`.

The earlier `z72-main.bin` matches the decoded master with CRC bytes removed;
`z72-main.statistical-bad.bin` differs and is rejected. Use fresh extraction.

## Milestones and limits

1. Exact container decode and master load/reset address.
2. First display/GUI initialization: port startup RAM, MMU, interrupt/controller,
   timers, peripheral responses and firmware-specific initialization assistance
   from evidence in C 1.70. Z7 startup addresses cannot be reused blindly.
3. Guest-rendered menu framebuffer with MENU/arrows/OK and a private screenshot.
4. Build the reference host privately and load Z72APP.BIN through it, if supported.
   Nothing has been built or tested for this milestone yet.

`nikon-z7ii` remains the paused load-only checkpoint. `nikon-z7ii-boot` adds
startup RAM, controllers and the inherited functional graphics/peripheral model.
Milestone 2 reaches native GUI initialization with explicit GDB startup assistance.
The WIP `tools/z72_boot.py --menu-input-probe` initializes the output layer and
uses a diagnostic zero-field panel record. Native arrows reach Setup, OK opens
Language and MENU returns to Setup, without the saved-cursor override. Initial
menu opening still uses a native assistance call; LCD scanout and the shooting
screen remain incomplete. The older `--menu-probe` retains its earlier blockers.
See HANDOFF.md for private evidence paths, reproduction and limitations.
No natural power-on or module host support is established. Cortex-A15 follows the
Z7 baseline and remains a modeling assumption. The boot profile runs both cores
within the master SoC for RTOS rendezvous. The load-only profile parks core1.
Neither vCPU represents the second EXPEED, which remains absent.

## Second EXPEED

The container has a distinct 8,834,370-byte slave member, SHA-256
`e0d2589cf036bbf8ce6e4c32f5f2bab61fe35e863660bf6a0ee8082d8a64e1bb`.
It is validated but not loaded or executed. A future second SoC needs its own
CPU/reset, local memory/MMU and interrupt/peripheral state, with the slave image
mapped according to its own startup code. Do not map it over the master ROM.

The reference `host/dual_host.h` defines peer window `0x40000000..0x4fffffff`,
slave state `0xc1017d60`, request/availability magic and a one-writer transfer
protocol. `host/slave_startup.c` requires cache publication/invalidation,
allocation, delay, transfer completion and bounded timeout behavior. Model the
native boot/mailbox handshakes before asserting peer readiness. A stub must
remain unavailable until those semantics are implemented. Both machine profiles
leave the entire second EXPEED absent, without synthetic acknowledgements.

`host/platform.h` supplies master native allocation/release, delay/tick and
cache-invalidate bindings; these differ from Z7. Later GUI/host work must use
those C 1.70 bindings and inspect the corresponding instructions locally.

## Milestone 4: exact r5 host and private module screenshots

Use immutable Git archive snapshots of the reference revisions recorded in
HANDOFF.md, extracted into private output directories. Do not switch or modify
the shared reference checkout. Preserve its MIT and font licenses in snapshots.
The tools below are independent GPL emulator tooling; no reference source or
firmware bytes are vendored into this repository.

With clang/lld/llvm-objcopy/llvm-nm already on PATH, run the reference builders
directly. The Windows adapter can instead use Zig's bundled clang/lld plus an
explicit LLVM objcopy. It changes executable resolution and supplies the text
symbol listing required by the host builder, without editing the reference:

```
python tools/z72_llvm.py --zig <ZIG_EXE> --objcopy <LLVM_OBJCOPY_EXE> <V0330_SNAPSHOT>/tools/build.py --stock-package <VERIFIED_STOCK_PACKAGE> --output <PRIVATE_R5_PACKAGE>
python tools/z72_llvm.py --zig <ZIG_EXE> --objcopy <LLVM_OBJCOPY_EXE> <REFERENCE_SNAPSHOT>/extensions/build_modules.py --output <PRIVATE_MODULE>
```

The package builder validates its input SHA/CRCs, exact published r5 output
hashes and roundtrip. Extract only its master for emulation using the same
reference builder's validated container routines (run this private script with
snapshot, package and new output path arguments):

```python
import hashlib, importlib.util, sys
from pathlib import Path
snapshot, package, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(snapshot / 'tools'))
spec = importlib.util.spec_from_file_location('reference_build', snapshot / 'tools/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
raw = package.read_bytes()
assert hashlib.sha256(raw).hexdigest() == build.R5_PACKAGE_SHA
members = build.container_members(b' ' * 32 + build.transform_payload(raw[64:]))
master, = [data for name, data in members if name.startswith(b'eg1840_mas_')]
assert hashlib.sha256(master).hexdigest() == build.R5_MASTER_SHA
with output.open('xb') as stream:
    stream.write(master)
```

The emulator keeps its exact original-stock board guard. The host harness first
loads stock, then overlays and reads back only differing r5 chunks before guest
execution. No slave code is mapped or executed. Run each module in a fresh output
directory; output includes private evidence.json, QEMU log and native GPU PNGs:

```
python tools/z72_host.py --master <ORIGINAL_MASTER> --host <R5_MASTER> --module <PRIVATE_MODULE> --output <NEW_PRIVATE_RUN> --keys left down down down down right down down ok
```

The first six keys reach Setup. The last three open Custom photo DISP pages for
the baseline/native-menus builds. Use just the first six for starlight-view's
first Setup row. Read HANDOFF.md for precise assistance, filesystem scope and
captured comparisons. These are GPU-surface screenshots; LCD scanout remains
unverified. Settings writes are unavailable and no camera/card is involved.
