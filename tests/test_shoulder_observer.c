/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Synthetic contracts for the passive shoulder observer. The tag-4 cases are
 * ExMikuPro's tests from WonderLantern z7-qemu PR #5; the Z 7II port adds
 * frame-completion, tag-1 and top-frame classification cases. No firmware. */
#include <assert.h>
#include <stdio.h>
#include "../qemu/nikon-z7-shoulder.h"

static unsigned feed(Z7ShoulderObserver *o, uint8_t *f, unsigned begin,
                     unsigned end, unsigned spi, unsigned bits, int64_t now)
{
    unsigned hits = 0;
    for (unsigned i = begin; i < end; i += 2) {
        hits += z7_shoulder_word(o, spi, bits, f[i] | f[i + 1] << 8, now);
    }
    return hits;
}

static void checksum(uint8_t *f)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < 255; i++) { sum += f[i]; }
    f[255] = 255 - sum;
}

static void upstream_tag4_contracts(void)
{
    uint8_t frame[256] = {0};
    frame[0] = 8; frame[2] = 112; frame[8] = 4;
    frame[252] = frame[253] = 1;
    frame[255] = (uint8_t)(255 - 8 - 112 - 4 - 2);
    Z7ShoulderObserver o = {0};
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 0);
    o.enabled = true;
    assert(feed(&o, frame, 0, 128, 0, 16, 0) == 0);
    assert(feed(&o, frame, 128, 256, 0, 16, 100000) == 1);
    assert(memcmp(o.frame, frame, 256) == 0);
    assert(feed(&o, frame, 0, 256, 1, 16, 0) == 0);
    assert(feed(&o, frame, 0, 256, 0, 8, 0) == 0);
    assert(feed(&o, frame, 0, 128, 0, 16, 0) == 0);
    assert(feed(&o, frame, 128, 256, 0, 16, 100000001) == 0);
    z7_shoulder_reset(&o);
    assert(feed(&o, frame, 0, 128, 0, 16, 0) == 0);
    z7_shoulder_reset(&o);
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 1);
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 1); /* duplicate observation */
    frame[2] = 111; checksum(frame);
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 0);
    frame[2] = 112; frame[0] = 7; checksum(frame);
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 0);
    frame[0] = 8;
    frame[8] = 5; checksum(frame);
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 0);
    frame[8] = 4; checksum(frame); frame[200] = 1;
    assert(feed(&o, frame, 0, 256, 0, 16, 0) == 0);
}

static unsigned push_all(Z7ShoulderObserver *o, const uint8_t *f)
{
    unsigned done = 0;
    for (unsigned i = 0; i < 256; i += 2) {
        done += z7_shoulder_push(o, 0, 16, f[i] | f[i + 1] << 8, 0);
    }
    return done;
}

static void z7ii_top_frame_contracts(void)
{
    uint8_t f[256] = {0};
    Z7ShoulderObserver o = {.enabled = true};
    f[0] = 8; f[1] = 2; f[2] = 20; f[8] = 1; f[9] = 0x5a;
    f[252] = 2; f[253] = 1; checksum(f);
    assert(push_all(&o, f) == 1 && o.frames == 1);
    assert(z7_shoulder_top_frame(o.frame) == 1);
    assert(!z7_shoulder_snapshot(o.frame));     /* tag 1 is not a snapshot */
    f[2] = 112; f[8] = 4; checksum(f);
    assert(push_all(&o, f) == 1 && o.frames == 2);
    assert(z7_shoulder_top_frame(o.frame) == 4 && z7_shoulder_snapshot(o.frame));
    f[2] = 21; f[8] = 1; checksum(f);           /* tag/length mismatch */
    assert(push_all(&o, f) == 1 && z7_shoulder_top_frame(o.frame) == 0);
    f[2] = 112; f[8] = 4; f[253] = 3; checksum(f); /* 252 < 253 */
    assert(push_all(&o, f) == 1 && z7_shoulder_top_frame(o.frame) == 0);
    f[253] = 0; checksum(f);                     /* 253 == 0 */
    assert(push_all(&o, f) == 1 && z7_shoulder_top_frame(o.frame) == 0);
    f[253] = 1; f[0] = 5; checksum(f);          /* other channel */
    assert(push_all(&o, f) == 1 && z7_shoulder_sum(o.frame) == 255);
    assert(z7_shoulder_top_frame(o.frame) == 0);
    o.enabled = false;
    assert(push_all(&o, f) == 0 && o.frames == 6);
}

int main(void)
{
    upstream_tag4_contracts();
    z7ii_top_frame_contracts();
    puts("PASS synthetic passive shoulder observer contracts");
}
