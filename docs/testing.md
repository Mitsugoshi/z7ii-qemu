# Tests and acceptance boundaries

## Firmware-free public checks

Run `sh tests/run.sh` on the prepared Linux host. This export passed:

| Check | Result | Scope |
| --- | --- | --- |
| Python unit tests | 11 passed | RAW input validation, CFA channel selection, levels, little-endian storage and padding |
| C renderer contracts | 270 passed | Synthetic path formats, fills, YUV storage, chroma, transparent source-over, strokes, caps, joins and bounds |
| C ISP contracts | 398 passed | Synthetic black/white RAW, padding, invalid dimensions, cache invalidation and recomputation |
| C shoulder observer contracts | Passed | Synthetic SPI0 framing, tag-1/tag-4 classification, checksum, trailer, gaps and resets (Z 7II top-display milestone 1) |
| Z 7II top-display parser and render contracts | 12 Python tests | Synthetic frames, checksum, observer log lines, raw frame files, PNG encoding, ex1840 identity checks, missing Unicorn, private output paths |
| Z 7II ex1840 replay (firmware-gated) | 4 Python tests, skipped unless `Z72_EX1840` is set | Your own ex1840 in Unicorn on a synthetic snapshot: validator pass/fail, redraw on change only, non-blank framebuffer; structure only, no pixel hashes |
| Z 7II top-display frame builder and Thumb encoder | 15 Python tests | Field table, spare/forbidden bytes, wire framing, spec errors, CLI, bin packing, the independent histogram reference, the M4a state matrix, hand-checked encodings; Capstone/Keystone cross-checks when installed |
| Z 7II histogram patch (firmware-gated) | 6 Python tests, skipped unless `Z72_EX1840` is set | Field ranges re-derived from your ex1840's checkers, patch confinement, trigger-off equivalence over 320 states, histogram pages against the Python reference, redraw sequence, demo render |
| ASan / UBSan | No diagnostics in the above C runs | Host pixel modules in those cases |
| Cold QEMU 10.2.4 build | Passed locally | Integration, compiler and linkage |
| Firmware-free QMP smoke | Passed locally | Display machine realization, status query and clean quit |
| Public launcher with local BYO firmware | 21 checks passed | Synthetic scene, RAW/ISP/LCD, pause/resume and three MENU roundtrips in one session |

The copied native icon fixtures and private RAW/output oracle were removed.
These synthetic checks do not establish pixel equivalence for every camera icon
or Nikon ISP behavior. ASan/UBSan here do not instrument the entire QEMU guest.

Public CI checks the reviewed inventory and reachable history, runs these
contracts, builds QEMU, confirms machine registration and generates synthetic
CMOS files. It uses no Nikon firmware and uploads no runtime artifacts. A green
CI result therefore does not certify original-camera boot or shooting UI.

## Local firmware-dependent verification

After starting a local `--photo-liveview` session with your own compatible MAIN:

```sh
python3 tools/verify_ui.py --url http://127.0.0.1:8787 --menu
```

Use a new `--output DIRECTORY` for a repeated run; earlier evidence is preserved.
Output defaults to `.local/ui-verification/`. The verifier checks input geometry,
actual RAW transfers, ISP completion, native processed-buffer scanout, scene
detail, red no-card pixels, pause/resume stability and continued processing.
It sends three native MENU roundtrips, checks scene-region recovery and confirms
the same session remains running. These screenshots and raw states stay local.

The scene comparison excludes parts of the UI that can change. A scene match
does not prove all overlays or arbitrary menu paths. Numeric ISO/shutter and
outlined text/icons need visual inspection of the actual guest screenshot;
the host does not synthesize them. In the local export verification, the final
native screenshot showed `1/30`, `ISO AUTO 3200`, black text/icon outlines and
the red no-card indicator over the generated color bars/ramp. The screenshot
and firmware-dependent result remain local and are not shipped. This document
does not pretend that visual inspection runs in public CI.

## Firmware-gated top-display replay

Set `Z72_EX1840` to your decoded `ex1840.bin` (from `tools/z72_firmware.py`) or to
the package member, install Unicorn (`pip install unicorn`), and run
`sh tests/run.sh`. Without both, the four replay tests and the six histogram
patch tests are skipped. They check the validator result, redraw counts, that
pixels are lit, and that the in-memory patch equals stock pixel for pixel when
its signature is absent and an independent Python drawing when it is present.
No firmware pixels or render hashes are stored in the repository.

## What to record

Record source/build and firmware fingerprints, assistance profile, input layout,
initial/final session identity, actual transfer/processing/scanout observations,
menu cycles, failure/unknown-access information and untested behavior. Include
the specific negative or invalid cases relevant to a device change.

Do not equate accepted key actions with successful shooting. No physical CMOS
protocol, AF/PDAF, MVD, recording, hardware add-on loading or flash acceptance
is certified by this test. The board has no complete VMState snapshot support.

## Firmware-free smoke transport regression

The smoke helper requires QMP replies to capability negotiation and the paused
status query. It then sends `quit` and requires a zero process exit within ten
seconds. It does not require a quit acknowledgement: QEMU's `qapi/control.json`
explicitly permits termination before that reply reaches the client.

Twelve synthetic TCP/process tests cover acknowledged quit, EOF/reset after
quit, missing/reset/error capability and status replies, an unexpected running
status, nonzero process exit and a quit timeout. Earlier replies remain mandatory;
accepting an absent quit reply does not accept a crash or a hung process.
