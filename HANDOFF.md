# Z 7II C 1.70 QEMU checkpoint

## Milestone 3 WIP - native menu pages drawn; LCD/input incomplete

Milestone 2 is committed as `8d8fb36`. Continuing past it now draws readable
Nikon Playback and Setup menu pages through native firmware graphics commands.
Milestone 3 is NOT passed: no main shooting screen, no verified LCD scanout, and
no verified MENU/arrows/OK navigation. Only two of the requested screen states
were obtained, through explicit diagnostic native menu requests.

Private screenshots (visually inspected; do not commit):
- `.local/z72/menu-probe01/menu-top-level-gui-blocked.png` - Playback menu.
- `.local/z72/setup-probe01/menu-top-level-gui-blocked.png` - Setup page.

These are the 720x480 native GPU GUI surface, not established LCD scanout.
The Setup run uses the native saved-cursor property (0x3b07 = 4), not arrow
input. The AO MENU decoder returns 1 but does not open the menu in this incomplete
application lifecycle. The helper has C 1.70 bindings for arrows/OK, unverified.
There is no host-painted UI, guest-code patch, slave execution or peer ack.

Reproduce with a fresh, nonexistent output directory:
```
python tools/z72_boot.py --menu-probe --output .local/z72/NEW-MENU
python tools/z72_boot.py --menu-probe --menu-cursor 4 --output .local/z72/NEW-SETUP
python tools/z72_boot.py --menu-probe --output-services --output .local/z72/NEW-OUTPUT
```
All three are WIP diagnostics, expected to exit nonzero at the recorded blocker.
Evidence JSON retains the unfinished fixture and register context; QMP captures
the guest surface before the owned process is terminated. Timeouts interrupt
before querying GDB. Exception-vector breakpoints stop before Nikon's logger.

Findings and next blockers:
- Create/default/resume the graphics worker before AppC; late context creation
  invalidates active graphics state. Full native create 0x1054bdea/default
  0x1054be34 includes bitmap cache, raster callbacks and synchronization.
- Native GUI event worker wrappers 0x1042b80c/822/832 (phase 3) remove the AppC
  queue allocation fault. GuiMnu needs resource registration 0x1044e32a before
  create/resume/start; otherwise its page registry is null.
- Without output-control services, menu-open 0x1044eca8 draws the complete GUI
  page, then blocks in an output request. `.local/z72/menu-probe01/evidence.json`
  and setup-probe01 record this: 218/227 GPU draws respectively, zero unsupported.
- Output-control phase-2 wrappers 0x1075b76c/7ca/7f6 advance that request but hit
  a data abort in exploratory render26: ABT LR 0x1048186c, faulting load at
  0x10481864. The bounded output-probe01 times out earlier in the output path;
  it does not independently reproduce that abort. The panel config
  pointer at *(b18084f8 + 4) is present but its pointee is zero. Native
  0x1048178c installs the panel parameters; 0x10448c3a supplies them through the
  output-control config path. Trace that producer/default-data branch next.
  Do not insert arbitrary panel timing or advertise second-EXPEED readiness.
- After completing the output config path, verify actual scanout descriptors,
  finish native input dispatch, and initialize the shooting GUI. The inherited
  LCD conversion/cadence model is experimental and not bit-accurate.

Private exploratory runs render12..26 explain the constructors/failures; they
are not milestone-3 pass evidence. The committed tool replaces those scratch
scripts with bounded, reproducible menu probes. M2 recheck in
`.local/z72/milestone2-02` passes with the new tool. No C changes since M2.

Checks for this WIP: Python compilation, repeat M2 entry, visual inspection of
both GUI pages, source diff check and publication inventory/history audit. The
output-control probe verifies the blocker, not a successful boot. Graphify is
refreshed locally and ignored. Prior native rebuild/load/hash checks and 351
synthetic renderer checks belong to M2; no broader camera claim follows.

Second EXPEED stays absent. Future work still needs slave-image reset/memory,
mailbox/window ownership, availability and IRQ handshakes, coherent transfers
and timeout semantics. These have not been replaced with synthetic peer replies.
No camera/card/E:, flashing, pushing, public repo, module-host work or writes to
the MIT reference checkout occurred.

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
