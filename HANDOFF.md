# Z 7II C 1.70 QEMU checkpoint

## Top-display milestone 5a - test module hook runs in the emulator

PASSED in the assisted emulator; no camera was used. The z7ii-extensions
`--top-display-test` build (v0.39.4-tdh1, SHA-256 `9e2d822b...`) loads on the
exact r5 host (v0.39.4 still targets r5, ABI 1): host status LOADED (11),
module result 0. `z72_host.py` needed two fixes: newer modules call the file
service path query `0x105bedc4` in settings init, which waited forever on the
absent file-service task (now shimmed: "missing" `0x043a0084` [I]); and
`--file GUEST HOST` exposes extra read-only card files (also `--host-polls`).
The feature is turned on through its own CFG record (`B:\EXTENSIONS\TDHIST.CFG`,
'TDH1', value 2 = test pattern), read by the module at startup [C].

Results [C]: the module task installs both inline hooks (sites `0x10205532`
and `0x106d0c3a` change, islands filled) and publishes the ramp every ~250 ms.
Its forced-send request is gated by `z72_photo_capture_idle()`, which is false
in the assisted state; with a recorded fixture byte (`0xb23f6a80` = 2) it posts
0x40 about every 531 ms of virtual time (2 Hz plus the 50 ms task tick). The EX
manager task does not run here, so each posted request is served by one HLE
call of its batch dispatcher `0x106d0a52(0x40)`. Each batch ran hook B (top
model marked dirty), Nikon's send pass, packer and hook A, and produced exactly
one valid tag-4 frame with 'H','G',1 and the expected ramp phase. Frames via
`0x107397ce` mode changes were also filled. In every frame only 0x01-0x03 and
the 32 bin bytes differ from stock, plus wire byte 255 (checksum, recomputed
by the transport, so the frames stay valid). With mode ON and no live source the
frames went out unchanged (`skip_no_fresh_bins`). Writing the module's mode word
to OFF over GDB (menu saves cannot write here) restored both call sites to the
stock words; later frames were stock and did not pass through the hook. No
guest exception. Rendering with `--patch histogram` shows the moving ramp;
without the patch every frame renders identically to a no-module stock run
(the MAIN record is unset, so that panel is blank). The new Setup row and its
3-row page render natively.

Not shown here: the real EX manager task waking on 0x40, live histogram
sources (no live view), and a populated status record. Evidence and scripts:
`.local/tdh/` (ignored), run `on01`, stock reference `stock01`.

## Top-display milestone 3 - synthetic frames and histogram research patch

PASSED in Unicorn function replay; nothing was flashed and no camera was used.
`tools/z72_shoulder_inject.py` builds valid tag-4 frames from JSON or `--set`
using the 65 checker ranges (re-derived from the image in a gated test).
Injection is offline only, because QEMU has no ex1840 core. `z72_shoulder.py
--patch histogram` patches the user's ex1840 in memory: a compositor hook
`0x0802D198` and a compare hook `0x0802C328` jump to our own Thumb code in the
zero cave `0x08054000`. With 'H','G',1 in bytes 0x01-0x03 it draws a 64-bin
histogram in rows 0-25 over the stock screen (rows 26-95 stay stock), and
payload changes redraw. Trigger-off output equals stock over 400 states,
including byte 4 = 0..255 and non-zero noise in all 44 spare bytes [C].
Histogram pages equal an independent Python drawing [C]. The raw research
image goes only to an ignored directory; no container is written.

Details: docs/z7ii.md, "Top-display milestone 3". Evidence: `.local/shoulder/m3-*`
(ignored). Checks: `sh tests/run.sh` with and without `Z72_EX1840`, the CLI
equivalence run (also via `--package`), and the publication audit.

## Top-display milestone 2 - render with the original ex1840 code

PASSED in Unicorn function replay; no camera was involved. `tools/z72_shoulder.py
--render DIR` replays captured tag-4 snapshots through ex1840's own receive,
publish and display handler `0x0802DFAC`. The handler includes the 65-field
validator, the change-driven redraw and the native 128x96 framebuffer. The tool
writes `shoulder-NNN.png` (1:1 and scaled) and a JSON report per frame into an
ignored directory. `z72_boot.py`/`z72_host.py --shoulder-render` renders after
the run, next to the GPU PNGs. ex1840 comes from the user's package through
`z72_firmware.py` and is checked against its pinned SHA-256; Unicorn is optional.

All captured MAIN frames pass the validator [C]. The boot frame redraws a blank
panel, because every field is unset [C]. The identical resent frames do not
redraw [C]. A synthetic snapshot draws a full status screen [C]. A change to
spare bytes only (signature or bins) does not redraw on stock ex1840 [C], so the
compare patch is still needed.

Details: docs/z7ii.md, "Top-display milestone 2". Evidence: `.local/shoulder/m2-*`
(ignored). Checks: `sh tests/run.sh` (16 shoulder Python tests, 4 of them gated
by `Z72_EX1840`, run here), a real boot with `--shoulder-render`, and the
publication audit.

## Top-display milestone 1 - passive frame capture

PASSED in the assisted emulator; no camera was involved. ExMikuPro's passive
SPI0 shoulder observer (WonderLantern z7-qemu PR #5) is ported, with its
attribution kept. It reports every channel-8 frame. `tools/z72_boot.py
--shoulder-frames PATH` enables it and the EX MCU test peer, then writes the
raw 256-byte frames and a JSON summary. `tools/z72_shoulder.py` parses them, and
`tools/z72_firmware.py` now also extracts and verifies `ex1840.bin`.

MAIN sends one tag-4 frame at boot [C]. Changes made in the native menu (image
quality, secondary slot) do not resend it [C], and neither do the
shoulder_countdown setters [C]. The EX manager task does not run in the assisted
state [I]. Calling the native EX model update `0x107397ce(1, mode)` with a new
mode resends one frame each time [C]; the payload is unchanged because the
per-mode table is 0xff. `--shoulder-resync` wraps this call.

Details, addresses and limits: docs/z7ii.md, "Top-display milestone 1".
Evidence: `.local/shoulder/` (ignored). Checks: native rebuild, `sh tests/run.sh`
(including the new C observer contracts and 6 parser tests), and the publication
audit.

## Milestone 4 - r5 host and three full modules loaded

Milestone 4 PASSED in the assisted emulator. Reviewed WIP 8398875: its nine-line
peer-alias read stub is limited to three aligned state words and returns zero
(unavailable). Native QEMU rebuild PASS. No peer acknowledgment or slave image
execution was added. Both master SoC cores remain distinct from the absent E6.

Built the unmodified reference tools/build.py from the verified original C 1.70
package, locally only. The complete r5 package SHA-256 matches the published
R5_PACKAGE_SHA in upstream tools/build.py at v0.33.0 (3fa532f):
`5620bc096b66f702106156711cbd0994bc876408081727b5dab1f1e0d8c9d91e`.
Master: `49d8526e6d3f872660ab408887ff62a51b4170aae650e24e5af4baf2ed4a8bc3`.
Slave: `495b5fffbf4ace89ab5fc9274f3c3ad372d351533c8d188d4d1e243e8729b6b7`.
All input/member/trailer CRC, exact output and roundtrip checks passed. The
published package includes a slave host; only its master member was emulated.
Published constants: https://github.com/JKWTCN/z7ii-extensions/blob/3fa532fc5b5ffed6bdbecb805f6b612efd6515eb/tools/build.py

Read-only Git archive snapshots, with original licenses, were used for full
master-module builds (no feature filtering or source edits):
- v0.33.0: `3fa532fc5b5ffed6bdbecb805f6b612efd6515eb`, 655404 bytes,
  SHA-256 `1d7b1e2f80e7641b6165b61855723c4c682e884b6edd46eb088cb8c62766f04b`.
  Also matches that tag's releases/latest/SHA256SUMS.
- native-menus: `d63965b4366f1f3f1cde55c4ab328f31475829c7`, 655980 bytes,
  SHA-256 `1498213aa6b09d6782fcc643007e02e697e521ebba8a069a8fde61f4635a36b2`.
- starlight-view: `042166e658d89974857d6fdfb29aa27e7a7d54ef`, 658464 bytes,
  SHA-256 `3c12bbd4ebc422f597ba736b60bdda78ecebca73c1eeb76b12a16d3b7aa2abdc`.

All three return host diagnostic LOADED (11), module result 0, through the real
r5 allocation/CRC/relocation/module-entry path. tools/z72_host.py validates the
exact host hash and module header/CRC, applies the host overlay before boot,
then uses the accepted native GUI/input bootstrap. It creates missing native
worker objects/registrations without resuming capture workers, supplies three
explicit AppC readiness bytes, and exposes only Z72APP.BIN using read-only GDB
filesystem entry shims. Configuration reads see absent files and use module
defaults; write-open fails. This validates host/module execution and native GPU
menus, not a physical SD controller, autonomous boot, or camera installation.
No diagnostic saved-cursor override, module success bypass or host-painted UI.

Private evidence and screenshots (all ignored; never commit):
- `.local/m4/baseline01/evidence.json`, `key-06-right.png`: v0.33.0 Setup rows.
- `.local/m4/native-menus02/evidence.json`, `key-06-right.png`: native-menus Setup
  rows reached by the same left/down/down/down/down/right sequence.
- `.local/m4/baseline02/key-09-ok.png` and
  `.local/m4/native-menus02/key-09-ok.png`: Custom photo DISP submenu, reached
  by two more down presses and OK. Both matching English pairs are byte-identical
  PNGs; these captures do not demonstrate a font or compact-summary difference.
- `.local/m4/starlight01/key-06-right.png`: Starlight view (photo Lv), OFF, at
  the top of Setup. Its evidence.json records the separate module identity.
- `.local/m4/native-menus01/`: additional row navigation and MENU return.
- `.local/m4/r5-package.bin.json`, build-host.log and sources.json: private build
  receipts. No build outputs or source snapshots are tracked.

Reproduction and toolchain adapter: see docs/z7ii.md, milestone 4. The reference
checkout is untouched (its other job's selected branch remains screenshots).
Second E6 still needs a separate reset/memory/MMU, peer window/mailbox ownership,
availability/IRQ, coherent publication and timeouts. The narrow zero state read
lets the r5 host skip its slave-module path; it cannot test any dual-E6 feature.
Validation: native QEMU rebuild; five fresh host/module capture runs; module
header/CRC rejection checks and Python compilation PASS. The public LLVM adapter
reproduces the exact r5 package and published v0.33.0 module hashes. Source diff
checks PASS; Graphify graph refreshed locally and remains ignored.
LCD source planes and shooting application lifecycle remain unfinished. No
camera, card/E:, flash, push, or reference-checkout writes occurred.


## LCD/shooting follow-up after milestone 4 - WIP

A fresh stock-assisted run with Z7_CAPTURE_TRACE=1 and Z7_LCD_SCANOUT_TEST=1
completed Setup navigation, a 1000-tick settle, MENU exit request and another
1000-tick settle without a fixture failure. Private evidence:
`.local/m4/display-followup01/evidence.json`, qemu.log, setup-gpu.png and
`after-menu.png`. The latter still shows Setup without the row highlight; it
is not a shooting screen. No LCD scanout frame was logged. Display MMIO shows
control/grid configuration, but no source-plane format/dimensions/stride or
source-address writes. No C/model behavior was changed in this follow-up.

Private verified-ROM inspection identifies two native submission paths:
- 0x104482d8: image descriptor r0, bank/update flag r1; derives source addresses
  from descriptor +0xf0/+0xf4 and invokes 0x1046c354, then derives geometry via
  0x1044abae and submits it through 0x1046c3c2.
- 0x104da5f6: analogous path using 0x104dd42c for address offsets and
  0x104da552 for geometry, followed by the same low-level source setters.
Neither path is established as active in the assisted menu lifecycle. Trace the
native producer/consumer handoff before calling these with any descriptor. Do
not invent source addresses, panel timings or frame-completion acknowledgments.
The inherited experimental scanout also assumes a 1024x682 YUV source; its
applicability to this camera's menu output remains unverified. Missing factory
panel data and AppC lifecycle remain blockers, independently of module loading.

## Milestone 3 WIP - native key navigation without cursor override

Current work is on public-source branch `main`, based on the clean publication
commit `b5fac03`. Local `dev` is historical/private work; never push it. The
owner approves each push. No push is authorized or performed here.

Milestone 3 is NOT passed: LCD scanout and initial MENU opening from the shooting
application are still incomplete. The shooting screen has not been reached.
There is now reproducible native arrow/OK navigation and MENU back navigation.
No saved-cursor property is used by the new input probe; no UI is host-painted.

Private screenshots from `.local/z72/native-input02/` (do not commit):
- `menu-top-level.png`: native Playback menu, initial diagnostic menu opening.
- `key-05-down.png`: Setup tab reached with left and four down presses.
- `key-10-ok.png`: Language submenu reached with right, three down, then OK.
- `key-12-menu.png`: MENU returns from Language to the Setup page.

The separate `.local/z72/native-input-up01/key-01-down.png` and `key-02-up.png`
show the highlight moving down to Playback folder and back up to Delete.
These captures are the 720x480 GPU GUI surface, NOT validated LCD scanout.
Evidence JSON records every assistance call, key, menu cycle and screenshot.

Reproduce in a fresh, nonexistent private output directory:
```
python tools/z72_boot.py --menu-input-probe --output <PRIVATE_OUTPUT> --keys left down down down down right down down down ok up menu
```
This is diagnostic startup assistance, including a zero-field virtual panel
record. It does not establish natural boot, a physical panel profile, or a
controller protocol implementation. AO publishes native press/release packets;
a diagnostic callback bridge passes them to Nikon's own running menu task.
Initial menu opening is still a separate native call. MENU is verified as a
submenu back action; opening MENU from a shooting screen remains unverified.
The older `--menu-probe --menu-cursor` path remains explicitly diagnostic and
is not used by the new captures.

Findings implemented in the probe:
- Native GUI output-layer create/default/resume (0x105784c8/105785e8/1057862c)
  creates the missing synchronization object. With it, menu-open 0x1044eca8
  returns normally instead of waiting on the absent layer event.
- Factory NVM record 0x18, length 0x500, is missing from the update package.
  The zero panel pointer caused the earlier abort at 0x10481864. The opt-in
  input probe allocates a diagnostic replacement, copies only the record
  signature from the verified guest at runtime, zeros all remaining fields,
  and installs it through 0x104d7376. No record bytes are embedded in source.
  Native panel command submission runs, but timing/calibration are unverified.
- GUI page stack 0x1063c1b8, timer defaults 0x10633e58, translation defaults
  0x104bf1aa, input ring 0x1053a9e4 and translator 0x1053aa20 are needed.
- Input-worker phase-1 create/default/resume must run, not just resume. Republish
  power-on after the worker exists: otherwise AO preserves a power-off state,
  and native menu event 1 requests an exit before queued arrows are processed.
- AppC and GuiMnu share an event channel. Request AppC leave before starting
  GuiMnu so AppC does not consume the menu packets. Full application lifecycle
  handoff still needs implementation; a second MENU requests AppC but does not
  produce the shooting screen in this assisted bootstrap.
- A delay fixture runs in the paused task's context. It lets other workers run
  but does not execute that task's event loop. The input probe explicitly runs
  the native menu cycle after each key, preserving exception-vector stops.

Remaining presentation work: the inherited LCD model expects valid source
plane addresses, dimensions and formats. `.local/z72/display-trace01/` enables
both capture MMIO tracing and the experimental LCD timer: native grid/output
configuration is observed, but source-plane descriptors are not submitted and
there is no LCD scanout frame. Direct QMP/GDB MMIO debug reads are unavailable;
use the private trace, not zero-filled bytewise pmemsave output, as evidence.
Do not substitute the GPU probe for proof of LCD presentation. Inspect the C
1.70 display-driver range around 0x1046bfaa/1046c3c2 and native output handoff.

Checks: bounded native input probes complete without exception/timeout; visual
inspection confirms Setup, Language, MENU back and down/up highlight movement;
Python compilation and source diff checks pass. No C changes or native rebuild
in this checkpoint. Previous rebuild/load and 351 renderer checks remain M2
results. Publication inventory/history audit and local Graphify refresh are
recorded with the WIP commit.

Milestone 4 has not been built or loaded. The reference `native-menus` checkout
was read only; its builder requires clang, lld, llvm-objcopy and llvm-nm. No
complete clang toolchain was found on the checked native build paths. Keep all
future reference snapshots, host/module outputs and firmware outside tracked
files, and never flash them.

Second EXPEED remains absent/stubbed, with no peer readiness or acknowledgments.
It still needs independent slave reset/memory/MMU, mailbox/window ownership,
availability/IRQ handshakes, coherent transfer/cache publication and timeouts.
No camera, card/E:, flashing, pushing, reference-checkout writes or license
mixing occurred. Runtime evidence remains ignored and private.

## Milestone 2 - first native GUI initialization reached

Reviewed WIP 38bff9c and rebuilt QEMU 10.2.4. The separate nikon-z7ii-boot
profile reaches the C 1.70 RTOS startup loop, then native AppC GUI initializer
0x10634ac2 through explicit diagnostic startup assistance. Reproduction:
`python tools/z72_boot.py --output .local/z72/NEW-RUN-NAME`.
Passing private evidence: `.local/z72/milestone2-01/evidence.json` and qemu.log.
This checkpoint stops on entry to GUI init; rendering and key input are pending.
Validation: native rebuild PASS; exact full-ROM load/readback and invalid-image
rejection PASS; 351 inherited synthetic renderer checks PASS (native Windows,
without sanitizers); Python compile and source diff checks PASS. Graphify code
graph refreshed locally. No physical camera acceptance/recovery claim.

Assistance calls native image-pool, graphics context/palette allocation,
power/system-report and AppC create/resume/start routines through GDB. No guest
code bytes are patched. This does not establish natural power-on. Both master
SoC cores run; they are not the two EXPEED processors. The second EXPEED remains
absent; its mailbox receive FIFO stays empty and no peer readiness is advertised.

C 1.70 ROM/RAM bounds and GPU upload/raster memory bounds have been ported.
The old Z7 whitelist had accepted the C 1.70 BSS as GUI memory accidentally;
the boot profile now explicitly accepts its observed BSS range. Output-PHY
configuration and remap latches are hypotheses, without synthetic peer replies.

Next: continue AppC past GUI init, port any remaining renderer bounds, initialize
GuiMnu lifecycle if needed, then drive native MENU/arrows/OK and verify the
shooting, MENU top-level and Setup screenshots. All private artifacts stay ignored.

Earlier direct-initializer probes (gui01..gui06) are diagnostics, not passing
boot evidence. Their exception logs identified missing graphics context/palette
initialization. An experimental NOR-identification stub was removed: the flash
commands were in the exception logger, not a successful GUI path.

User authorized milestones 2 and 3 together; continue after the milestone-2
commit. No camera/card/E:, flashing, pushing, or reference-checkout edits.

Standalone local GPL-2.0-or-later repository on branch `z7ii-c170`.
Baseline import: `9fb0b1e`. No remote is configured.
Read [the port notes](docs/z7ii.md) for build/decode/check commands and scope.

Milestone 1 implementation: exact stock package decode with member/trailer CRC
checks; independent `nikon-z7ii` board; 48 MiB ROM at `0x10020000`; exact master
size/hash guard; generic loader resets CPU0 PC to `0x10020000`. The second
master core is powered off. The second EXPEED is absent and never acknowledges
requests. Guest execution is deliberately paused for the load checkpoint.

Fresh container extraction validates all five members. Existing `z72-main.bin`
matches the new master minus its trailing CRC. The statistical-bad main does not.
Full master hash is `478caf02dba41fa9144c0c4b6e1a051dc556d40e51a79a308bdd1169efb9dbbe`.
Private decoded output and evidence: `.local/z72/`.

Milestone 1 PASSED on 2026-12-10. Native QEMU 10.2.4 built successfully.
The paused load check verified reset PC 0x10020000 and all 38,239,098 ROM bytes
against the exact master SHA-256. Invalid firmware was rejected by the board.
No guest instructions were executed; the check terminates its QEMU process.
Binary SHA-256: 582d64b03df3165f0078b4628c4b03324bb0912dff994d487d988a3e7425f4a2.

Evidence: .local/build-manifest.json, .local/build-incremental.log,
.local/z72/decode.json, earlier-main-check.json, load-check.json and load.log.
An initial ROM-owner registration error was corrected to NULL (the inherited
Z7 convention); the final incremental build and full readback then passed.
The failed attempt logs are retained privately and are not passing evidence.
Decoder invalid-input check and Python compile checks passed. Graphify 0.9.129
code graph refreshed locally; generated graph remains ignored.
No GUI/display initialization, menus, screenshot or module loading is claimed.

Next milestone: boot to first display/GUI initialization. Inspect the exact
C 1.70 reset path before adding RAM/MMU, GIC, timer and peripheral hypotheses.
Do not reuse Z7 firmware startup assistance or UI addresses without checking.
The current load-only machine has no RAM/peripherals and is not a boot model.

Second-EXPEED follow-up: separate slave image and address space/reset; peer
window and mailbox/availability protocol; interrupts; coherent transfer/cache
publication semantics and timeouts. See docs/z7ii.md and the separate read-only
reference host/dual_host.h, slave_startup.c, slave_loader.c and platform.h.

Stop after this milestone commit. No camera, card/E:, flash, push, public repo,
or changes to Aspeculum/z7ii-extensions are authorized by this job.
