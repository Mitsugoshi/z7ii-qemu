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

`--file GUEST_PATH HOST_PATH` exposes one more read-only card file, for
example a module CFG record such as `B:\EXTENSIONS\TDHIST.CFG`; `--host-polls`
waits longer for the host worker. The first six keys reach Setup. The last three open Custom photo DISP pages for
the baseline/native-menus builds. Use just the first six for starlight-view's
first Setup row. Read HANDOFF.md for precise assistance, filesystem scope and
captured comparisons. These are GPU-surface screenshots; LCD scanout remains
unverified. Settings writes are unavailable and no camera/card is involved.

## Top-display milestone 1: passive frame capture

Claims are marked [C] confirmed in this emulator or the owner's image, or
[I] inferred. None of this has been tested on a camera.

### What was added

- `qemu/nikon-z7-shoulder.h`: ExMikuPro's passive SPI0 observer from WonderLantern
  z7-qemu PR #5, with its notice kept. It never drives FIFOs, ACKs or IRQs. The
  Z 7II port reports every completed 256-byte frame on channel 8, not only valid
  tag-4 snapshots. It also classifies tag 1 (20 bytes) and tag 4 (112 bytes).
  `Z7_SHOULDER_OBSERVE=1` turns it on for the graphics profiles. QEMU then prints
  `Z7_SHOULDER_WIRE ... index channel route length tag sum trailer valid vtime_ns
  data=<512 hex>`. Valid tag-4 frames also keep the upstream `Z7_SHOULDER_FRAME`
  line.
- `tools/z72_shoulder.py`: a strict parser for those log lines and for raw frame
  files. A raw frame file is a series of 256-byte frames with a JSON summary
  beside it.
- `tools/z72_boot.py --shoulder-frames PATH` (also in `z72_host.py`): turns on the
  observer and the diagnostic EX MCU test peer (`Z7_EXMCU_TEST_DEVICE=1`). After
  the run it writes every channel-8 frame to PATH and a summary to PATH.json. It
  refuses a path inside the checkout unless Git ignores that path, so use `.local/`.
- `tools/z72_boot.py --shoulder-resync MODE...`: a diagnostic native call that
  makes MAIN send more frames (details below).
- `tools/z72_firmware.py` now also writes `ex1840.bin` from the same package. This
  is the EX/top-display MCU member `ex1840_013000`, version 01.30.00, loaded at
  `0x08000000`. The member is 524,290 bytes and its CRC-16/XMODEM is zero. The
  tool checks its SHA-256 `cb10af00...`, then strips the 2-byte trailer, giving
  image SHA-256 `1c1c0aed...`. The planned code cave `0x08054000..0x0805ffff`
  (sector 6) is all zero in the owner's image [C].

```
python tools/z72_firmware.py --package <Z7_2_0170.bin> --reference <z7ii-extensions>
python tools/z72_boot.py --output .local/shoulder/run01 --shoulder-frames .local/shoulder/run01/frames.bin \
    --menu-input-probe --keys left down right down down down down down down ok down ok --shoulder-resync 1 1 0
python tools/z72_shoulder.py --frames .local/shoulder/run01/frames.bin
```

Without a peer MAIN sends no SPI0 traffic at all [C], so the capture flag always
turns on the test peer. That peer is a diagnostic stub, not ex1840.

### Observed frames

- Boot [C]: MAIN sends exactly one top-display frame. It is a channel 8, route 2,
  length 112, tag 4 snapshot; the byte sum is 255 and the trailer is 1/1. It goes
  out at about 0.78 s virtual time, before the first boot checkpoint `0x1020018c`,
  so it comes from MAIN's own startup and not from any assistance call. Its payload
  is the "unset" record (mostly 0x00/0xff). In the earlier Unicorn ex1840
  replay this frame drew a blank panel, with 0 lit pixels [C; reproduced by the milestone-2 tool]. No tag-1 frame was seen.
- Call chain for that frame [C, breakpoints]: the EX link state machine
  (`0x106d109a`) calls `0x1061d482` -> `0x107397ce`. That calls the EX model service
  object `0xb18a87d8`, vtable +0x34 = `0x1052eb8a(flags=1, mode=0)`. It calls each
  model's update hook; the top-display model's hook is `0x1077e90e`. Next comes the
  send pass `0x1052e62a`, which sends only dirty models. After that come the getter
  `0x1077ea00`, the EX send `0x102054fe`, the channel-8 dispatcher `0x10430190` and
  the tag-4 packer `0x1043028e`. The packer reads the record at `0xb18a890c` and
  writes the snapshot to `0xb25db134`.
- These do not cause a resend [C]:
  - Changing real settings through the native menu with the milestone-3 key path.
    Secondary slot function changed Overflow -> Backup, and Image quality changed
    NORM -> BASIC*; both changes were confirmed in GPU screenshots. The record at
    `0xb18a890c` stayed byte-identical.
  - The shoulder_countdown setters `0x106cf611(0x14, 1)` and
    `0x1034ffad(0x1b49, 15 s)`.
  - Settling for 2000 ticks.
  - `Z7_EXMCU_NO_LENS=1`. This stops the roughly 350 channel-13 lens retries but
    changes nothing on channel 8.

  No model service method was hit during any post-boot fixture or settle [C]. The
  setters only store a value, mark it dirty and set event flag 0x40 on object
  `0xb25d8720`. The EX manager task that would consume that flag and refresh the
  models does not run in this assisted state [I].
- What does cause a resend [C]: `0x1077e90e` marks the top-display model dirty only
  when `flags & 1` is set and `mode` differs from the stored byte `0xb18a88a4`.
  So each `--shoulder-resync` call with a new mode sends exactly one more tag-4
  frame, and calling again with the same mode sends nothing. For example, modes
  1, 1, 0 give 1 -> 2 -> 2 -> 3 frames. This held after the plain boot and after
  the menu-input probe. The mode selects a byte from the per-mode table
  `0xb18a88b8` for record +3 (snapshot byte 8). In the assisted state that table
  is all 0xff, so the resent payload is identical to the boot frame [C]. The table
  is probably the panel drive/contrast per power mode, loaded from settings [I].
  MAIN itself calls this path on EX link-state changes [I].

These findings do not show how a natural camera refreshes the top display. Two
pieces are missing: the EX manager task, and the property notifications that the
shooting application would send. Until those are modelled or assisted, real
settings cannot reach the frame. A histogram data path therefore needs one of
two approaches: a module-driven send, or injection of synthetic frames (plan M5).

Private evidence (ignored): `.local/shoulder/m1-final/` (boot, image-quality
change, resync 1/1/0 -> 3 frames), `boot01`, `menu01`, `iq01`/`iq02` (menu
changes, no resend), `nolens01` (setters), `resync01`-`05`, `trace01`/`trace02`,
`first01`/`first02` (call-chain breakpoints).

## Top-display milestone 2: render with the original ex1840 code

Claims are marked [C] confirmed in this emulator or the owner's image, or
[I] inferred. None of this has been tested on a camera, and the PNGs are
replays of MCU functions, not a photographed panel.

### What was added

- `tools/z72_shoulder.py --render DIR`: replays each valid tag-4 snapshot through
  the original ex1840 01.30.00 code in Unicorn. The replay is ported from
  WonderLantern z7-qemu `tools/shoulder_display.py` (ExMikuPro, PR #5), which came
  from z6-qemu. Per frame it runs:
  1. receive `0x0802BC38`, then publish `0x0802E074`. The tool checks that the
     published state at `0x20018AD4` equals the payload plus its u16 length.
  2. the native display handler `0x0802DFAC`. This is the whole handler, not just
     the compositor: the 65-field validator `0x0802BCB4`, the panel-setting step
     for byte 8, the mode switch on byte 0x0A and, in mode 0, the change compare
     `0x0802C328`. When the compare finds a change, it runs clear+compose
     `0x0802C604` into the native framebuffer `0x20018BB8`, copies the state to the
     previous-state buffer and calls the flush `0x0802D9A4` [C].
- MCU state carries over between frames, so a frame that repeats the previous
  validated fields does not redraw. This matches the native code [C].
- Event posting `0x080214FE` is skipped, because no MCU RTOS runs. Error posts
  `0x0802146C` are recorded. Peripherals are plain RAM, so panel transfer time,
  RTOS stack use and reentrancy are not modelled.
- Outputs (in an ignored directory only; repository paths that Git does not
  ignore are refused):
  - `shoulder-NNN.png`: 128x96 grayscale, lit pixel = white.
  - `shoulder-NNN-4x.png`: the same, scaled (`--scale 1..16`, default 4).
  - `shoulder-NNN.json`: the report for that frame. Fields:
    - `validator_return`, `validator_ok`, `failed_field`
    - `mode`, `compare_equal`, `redraw`, `composes`, `flushes`
    - `mcu_errors`, `lit_pixels`
    - payload, framebuffer and PNG SHA-256 hashes
    - observer index and virtual time
  - `shoulder-render.json`: a summary of all frames.

  NNN is the frame's position in the capture. Invalid frames and tag-1 frames are
  listed as skipped.
- Firmware input follows `tools/z72_firmware.py`. The default `--ex1840` is
  `.local/z72/ex1840.bin`, which that tool extracts from the user's package. You
  can also pass the package member itself (with its CRC trailer), or
  `--package <Z7_2_0170.bin> --reference <z7ii-extensions>` to extract ex1840 in
  memory. Two SHA-256 pins are checked:
  - the member, `EX_MEMBER_SHA` `cb10af00...`, plus its CRC
  - the image, `EX_IMAGE_SHA` `1c1c0aed...`

  The tool also checks the startup table, the initialized-data hash, the accessor
  table and the handler literals before it runs anything.
- `tools/z72_boot.py --shoulder-render [EX1840]` (also on `z72_host.py`) turns on
  capture. If `--shoulder-frames` is not given, it writes
  `<output>/shoulder-frames.bin`. When QEMU exits, it renders into the run
  directory next to the GPU screenshots and records a `shoulder_render` event in
  `evidence.json`. ex1840 and Unicorn are checked before QEMU starts.
- Unicorn (`pip install unicorn`; 2.1.4 was used) is needed only for rendering.
  It is not in `requirements.txt`, and CI does not use it.

```
python tools/z72_shoulder.py --frames .local/shoulder/m1-final/frames.bin --render .local/shoulder/m2-render-m1
python tools/z72_boot.py --output .local/shoulder/m2-boot01 --shoulder-render \
    --menu-input-probe --keys left down --shoulder-resync 1 0
Z72_EX1840=.local/z72/ex1840.bin sh tests/run.sh   # also runs the ex1840 replay tests
```

### Results

- The validator returns `state[0x70]` (0x70) when all 65 fields pass. Otherwise
  it returns the offset of the first failing field, and posts error `0x426A` with
  `value | offset << 24`. It skips that post when the same field failed last time.
  The handler ignores the result and draws anyway [C].
- The 65 validated offsets are read at run time from `0x2000E940` and their
  checkers from `0x2000EA88`. Brute-forcing each checker on the owner's image
  gives these ranges [C]:
  - digit fields 0-9, plus 255 for blank (a few also allow 11 or 12)
  - flags 0-1
  - selectors 0-3, 0-4, 0-5 or 0-8
  - byte 0x39 0-2 and byte 0x66 0-9
  - bytes 0x08 and 0x5E accept any value
- The spare bytes `0x01-0x03` and `0x26-0x2B` are not among the validated
  offsets [C].
- The change compare loops over the same 65 offsets. It ignores index 2 (byte
  0x08), which the handler applies separately through `0x0802DEB8` [C]. A frame
  that changes only spare bytes (the planned 'H','G',page signature and bins)
  passes the validator but does not redraw [C]. This is why the histogram plan
  needs the compare patch.
- Captured MAIN frames [C]: three tag-4 frames, from `.local/shoulder/m1-final`
  and from the new run `m2-boot01` (boot, then resync modes 1 and 0):
  - All three pass the validator (return 0x70) with no MCU errors.
  - The boot frame redraws, because its byte 0 (4) differs from the zeroed
    previous state. It composes a blank panel: 0 lit pixels.
  - The two resent frames are byte-identical to the boot frame. They compare
    equal and do not redraw.
  - The "unset" record keeps every digit at 255 (blank) and every flag at 0.
    That explains the blank panel [I].
- Synthetic snapshot [C]: a self-made state (digits 1-9, flags 1, selectors 2;
  see `synthetic_snapshot()` in the tests) passes the validator and redraws once.
  It lights 3,035 pixels, with all three horizontal thirds of the panel drawn
  (the test checks more than 500 in total and more than 50 per third).
  - Repeating it does not redraw.
  - Changing the drawn digit at 0x11 redraws and changes pixels.
  - Changing byte 0x0C to 9 fails the validator at 0x0C and posts `0x426A`.

  Changing digit 0x10 or 0x1D redraws but leaves the pixels unchanged with these
  flags. Those fields are not drawn in this layout [C].

Private evidence (ignored): `.local/shoulder/m2-render-m1/`,
`.local/shoulder/m2-render-pkg/` (the same frames, with ex1840 extracted from the
package in memory), and `.local/shoulder/m2-boot01/` (shoulder PNGs next to the
GPU screenshots).

## Top-display milestone 3: synthetic frames and the histogram research patch

Claims are marked [C] confirmed in this replay or the owner's image, or [I]
inferred. Everything here is Unicorn function replay of ex1840. Nothing was
flashed or run on a camera, and no update container or package member is
written. The emulator says nothing about update acceptance, MCU recovery,
RTOS stack use or panel timing.

### Synthetic frames (`tools/z72_shoulder_inject.py`)

- `FIELDS` lists the 65 validated offsets and the values each checker accepts.
  The values were found by calling every checker (table `0x2000EA88`) on all
  256 values; the firmware-gated test re-derives them from your image and
  compares [C]. Ranges: tag 0x00 = 4; flags 0-1; selectors 0-2, 0-3, 0-4, 0-5
  or 0-8; digits 0-9 and 255, some also 11 (0x13, 0x1D, 0x1E, 0x5B, 0x5D,
  0x67) or 11-12 (0x5C); hex 0-15 and 255 (0x21, 0x22); 0x66 0-9 without
  blank; 0x08 and 0x5E any value. `--describe-fields` prints the table.
- The 'area' column is where a field's pixels changed over 400 random valid
  states [C]. Meanings (shutter, aperture, battery, shots remaining) are [I]:
  they are read off the rendered layout, not from MAIN's model.
- Spec keys: `fields` (range-checked; `--allow-invalid` to test the
  validator), `spare` (only the 44 always-zero bytes; 0x04, 0x08 and 0x0A are
  refused with the reason), `unvalidated` (MAIN-written 0x04, 0x06, 0x41),
  `histogram` (signature plus 64 bins), `base` (`blank` = digits 255, rest 0;
  `zero`; `previous`, the default after the first frame) and `repeat`. Frames
  are sealed 256-byte channel-8 route-2 wire frames with trailer 1/1, written in
  the capture format, and render through the same `--render` path.
- `--set OFF=VAL` (repeatable) and `--histogram B0,..,B63` build one frame from
  the command line.
- Injection is **offline only**. QEMU has no ex1840 core: the EX test peer only
  answers MAIN's link, and the observer is read-only, so nothing in QEMU would
  consume an injected tag-4 frame. Putting bytes into MAIN's own snapshot also
  does not work: the packer clears the buffer and rebuilds it from the model
  record on every send [C, milestone 1 trace]. That needs the MAIN module hook
  (plan M5a).

### Histogram patch (`tools/z72_shoulder_patch.py`, `--patch histogram`)

Built in memory from your verified ex1840 01.30.00 image, never from a file in
the repository:

| Site | Change |
|---|---|
| `0x0802D198` compositor entry, 6 bytes | `b.w 0x08054000` + `nop` |
| `0x0802C328` change compare, 4 bytes | `b.w` to the compare hook in the cave |
| `0x08054000` cave, 256 bytes | hook code, two literals, the 32 bin offsets |

- Before patching, the tool checks that sector 6 from `0x08054000` to
  `0x0805FFFF` is all zero, that the two literals behind the displaced
  prologues are the accessor table `0x2000E984` and the field-offset table
  `0x2000E940`, and that the displaced instructions are `push.w {r4-r8,lr}; ldr
  r6,[pc,#0xd0]` and `push {r4,r5,lr}; ldr r5,[pc,#0x20]` [C]. Only those
  callers exist: one `b.w` to the compositor (`0x0802C61A`) and one `bl` to the
  compare (`0x0802E00A`) [C, direct branches only]. Sector 7 (version marker and
  footer) is unchanged, and ex1840's own startup and initialized-data hash still
  pass on the patched image [C].
- The cave is assembled by a small built-in Thumb encoder from the listing in
  `cave_listing()`. No Nikon bytes are copied: the displaced stock instructions
  are written as mnemonics and re-encoded. Tests check hand-known encodings and
  decode the cave with Capstone; Keystone 0.9.2 assembles the same listing to the
  identical 256 bytes [C].
- **Trigger:** bytes 0x01, 0x02, 0x03 = 'H', 'G', 1. Stock MAIN never writes
  them [C, plan section 2]. Any other value, including 'H','G' with page 2,
  runs the stock path.
- **What stays visible (design choice):** the hook first calls the stock
  compositor, so the full status screen is composed. Then it clears rows 0-25
  only and draws the histogram there: 64 bars, 2 px wide, height `v + v//2`
  (0-22 px), baseline on row 25. Rows 26-95 stay stock pixel for pixel [C]. That
  keeps the middle row (including the battery icon), the ISO row and the bottom
  row (release mode, shots remaining, the card message such as "CE") visible.
  The hidden top band holds fields 0x0C-0x14 and 0x18-0x22 (shutter/aperture
  digits and their markers) [C]. This was chosen over "fall back when a warning
  field is set" because no field is yet known to mean "warning" [I]. A warning
  drawn only in the top band (for example an error code in the shutter digits)
  would be hidden while the page is on [I]; the MAIN module would have to drop
  the signature in that case.
- **Bins:** 64 x 4 bits in the 32 always-zero bytes 0x26-0x2B, 0x33-0x37,
  0x3B-0x3F, 0x42-0x47, 0x53-0x57, 0x5F-0x63, two per byte, high nibble first.
- **Compare patch:** if the current or the previous state carries the
  signature, bytes 0x00-0x6F are compared and any difference redraws.
  Otherwise the stock compare runs. So bin-only changes redraw, a repeat does
  not, and removing the signature redraws the stock screen [C].
- Stack: the histogram path pushes 20 bytes before calling the stock
  compositor. The display task's stack size is still not checked [I].
- `--patched-image DIR` writes the raw 512 KiB image
  (`ex1840-histogram-research.img`, no CRC trailer, no update name) and a JSON
  description including the listing, only to an ignored directory. It is for
  emulation; never flash it.

### M4a equivalence and histogram reference [C]

`z72_shoulder.py --patch histogram --equivalence N` (N >= 300) and the gated
tests run stock and patched ex1840 side by side through the whole display
handler, with state carried between frames:

- **Signature absent:** 400 states (also 300 and 320 in other runs). Snapshot
  byte 4 takes every value 0-255. Every one of the 44 spare bytes holds a random
  non-zero value. Bytes 0x06 and 0x41 are random, and the set includes exact
  repeats and spare-only changes. Framebuffer, validator result, mode, compare
  result, redraw, compose/flush counts and MCU errors are identical in every
  state: 0 mismatches.
  - NULL glyph descriptor: with a digit value of 11 or 12 in 0x5B-0x5D and
    particular 0x59/0x5A selectors, the glyph lookup 0x0802D2B0 returns 0 and
    0x0802D3A4 reads a descriptor at address 0x0-0x7 [C]. With address 0
    unmapped, 23 of the 400 states faulted in Unicorn on both sides; the
    M3 run counted those fault pairs as matches, so they were not compared.
    The renderer now maps a read-only alias of the executed image at 0x0
    (`flash_alias`, default on), because a Cortex-M with flash at 0x08000000
    normally aliases boot flash there and reads vector-table bytes instead of
    faulting [I]. With the alias, all 400 states are compared
    (`states_compared` 400, `stock_faults` 0, 21 states read the alias) with 0
    mismatches [C]; reads of the alias are reported per frame as
    `alias_reads`. With `flash_alias=False`, faulting pairs are excluded from
    `states_compared` (377 of 400). Whether MAIN can produce that combination
    is unknown [I].
- **Signature present:** 40 random valid states with random bins. Each page
  equals `reference_page()`, which draws the bars pixel by pixel in Python over
  the stock frame, and rows 26-95 equal stock. Every bin change redraws, and the
  validator passes.
- Captured MAIN frames (`m1-final`) render identically with the patch: one
  blank redraw, then no redraws.
- The same check passes with ex1840 extracted from the package in memory
  (`--package ... --reference ...`).

### Demo

```
python tools/z72_shoulder.py --describe-fields
python tools/z72_shoulder.py --set 0x10=4 --histogram "$(python3 -c "print(','.join(['8']*64))")" \
    --frames .local/shoulder/x/frames.bin --render .local/shoulder/x --patch histogram
python tools/z72_shoulder.py --inject .local/shoulder/m3-inject/spec.json \
    --render .local/shoulder/m3-inject/patched --patch histogram
python tools/z72_shoulder.py --patch histogram --equivalence 400
python tools/z72_shoulder.py --patch histogram --demo .local/shoulder/m3-demo \
    --patched-image .local/shoulder/m3-image
```

The demo has 10 frames: a status screen, five histograms (one repeated), a
status change under the page, page id 2, then the signature removed. It writes
`patched/` and `stock/` frame PNGs, `demo-sheet.png` (top row patched, bottom
row stock) and `demo.json`. Result [C]: 9 patched redraws against 3 stock. The
repeat does not redraw. Page 2 and the final frame equal stock exactly.

Still open: the MAIN side (module hook at `0x10205532`, forced sends, a
histogram source), the read set of the spare bytes outside the display handler,
handler modes 1-3, the display task's stack margin, panel smear at 2-4 Hz, and
every flash gate in the plan. Rendering with the patch from `z72_boot.py
--shoulder-render` is not wired; render the capture afterwards with
`z72_shoulder.py --frames ... --render ... --patch histogram`.
