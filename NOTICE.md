# Research, rights and distribution notice

WonderLantern is an independent research and learning project. Its purpose is
to understand camera software behavior and build reusable emulation tools.
It is not affiliated with, sponsored by, or endorsed by Nikon Corporation.

Nikon retains its rights in its software, firmware, trademarks and other
materials. This public distribution includes no Nikon private source code,
original or decrypted proprietary firmware, boot image, ROM/RAM/flash dump,
encryption key, calibration dataset, extracted font/icon asset or camera UI
screenshot. Users obtain and retain any required firmware input themselves.

The board implementation and its interface constants describe experimental
behavior observed during independent research. Interface addresses, masks,
geometries, version checks and hashes identify interoperability conditions;
they are not a publication of Nikon's program code. The host tools read an
explicit local firmware path and never download Nikon firmware.

The public tools operate on a local QEMU guest. No physical-camera USB access,
firmware installer, signing material, privileged-camera payload or flash writer
is included. Do not mistake simulated boot success for a camera installation
method.

The research-purpose statement describes the project and does not restrict
rights granted by its GPL license. Third-party materials retain their own
licenses and rights. No WonderLantern license grants permission to redistribute
Nikon firmware or other material you do not have the right to publish.

## Source licenses

WonderLantern overlay, tools, tests and documentation: GPL-2.0-or-later,
unless a file states otherwise. See COPYING.

The integration script modifies locally obtained QEMU source. QEMU is released
overall under GPLv2 with specific licenses on some components. The retained
upstream LICENSE notice is in LICENSES/QEMU-LICENSE.txt; the verified upstream
archive retains its full notices. QEMU is a trademark of Fabrice Bellard.

No Magic Lantern source is bundled. Magic Lantern was an architectural
reference for emulator-assisted camera research. NumPy, Pillow, GLib and other
build/runtime dependencies are installed separately and retain their licenses.

Independent November20 renderer changes preserve zero-opacity source-over as
an exact storage no-op, including YUV luma/chroma/alpha planes. This modified
software model still uses approximate color conversion and does not establish
the camera GPU's bit-level behavior. Synthetic renderer tests and private native
repaint controls have separate scopes; no Nikon graphics resources are bundled.

## Independent Z 7II port

The Z 7II machine and local decode/load-check tools are independent modified
work by tylermcm, based on WonderLantern z7-qemu, under GPL-2.0-or-later.
JKWTCN z7ii-extensions is a separately licensed MIT reference; no reference
source, encoding tables, firmware or keys are vendored by this port.

The passive shoulder (top-display) SPI0 observer in `qemu/nikon-z7-shoulder.h`
and its tag-4 test cases are ported from ExMikuPro's contribution to
WonderLantern z7-qemu (pull request #5, merge 03c06c1), GPL-2.0-or-later.
The Z 7II port extends it with frame-completion reporting and tag-1
classification; no ex1610/ex1840 code, font, icon or captured frame is bundled.
The ex1840 function replay in `tools/z72_shoulder.py` is ported from
`tools/shoulder_display.py` in the same contribution (itself ported from
WonderLantern z6-qemu), GPL-2.0-or-later, and adapted to the Z 7II display
handler, validator and change compare. It runs only the user's own ex1840
image, checked by SHA-256; no firmware bytes, fonts or rendered pixels are included.
The synthetic frame builder (`tools/z72_shoulder_inject.py`) and the research
histogram patch with its Thumb encoder (`tools/z72_shoulder_patch.py`) are
original to this repository; the patch is assembled from its own listing and
applied in memory to the user's image only.
