/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Passive shoulder (top-display) SPI0 observer.
 *
 * Origin: ExMikuPro's Z7ShoulderObserver from WonderLantern z7-qemu pull
 * request #5 ("Add optional Z7 shoulder LCD replay using original ex1610
 * functions", merge 03c06c1), GPL-2.0-or-later. z7_shoulder_word() keeps the
 * upstream Z7 C3.80 contract. The Z 7II port (tylermcm) splits byte
 * accumulation from classification so every completed 256-byte SPI0 frame
 * can be reported, and adds z7_shoulder_top_frame() for channel-8 tag-1/tag-4
 * frames observed from Z 7II C 1.70 MAIN.
 */
#ifndef NIKON_Z7_SHOULDER_H
#define NIKON_Z7_SHOULDER_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

/* Independent observer state. Never used to drive guest-visible registers,
 * FIFO contents, ACKs or IRQs. Fixed-size framing is specific to Z7 C3.80
 * and, as observed in this port, Z 7II C 1.70.
 * Disable/config changes and a 100ms virtual gap discard partial messages. */
typedef struct Z7ShoulderObserver {
    bool enabled;
    unsigned count;
    unsigned frames; /* completed 256-byte frames since enable (Z 7II port) */
    int64_t last_ns;
    uint8_t frame[256];
} Z7ShoulderObserver;

static inline void z7_shoulder_reset(Z7ShoulderObserver *o)
{
    o->count = 0;
}

/* Accumulate one 16-bit SPI0 word; true when a 256-byte frame completed. */
static inline bool z7_shoulder_push(Z7ShoulderObserver *o, unsigned spi,
                                    unsigned bits, uint16_t word, int64_t now)
{
    if (!o->enabled || spi != 0) {
        return false;
    }
    if (bits != 16) {
        z7_shoulder_reset(o);
        return false;
    }
    if (o->count && (now < o->last_ns || now - o->last_ns > 100000000)) {
        z7_shoulder_reset(o);
    }
    o->last_ns = now;
    o->frame[o->count++] = word & 0xff;
    o->frame[o->count++] = word >> 8;
    if (o->count != sizeof(o->frame)) {
        return false;
    }
    o->count = 0;
    o->frames++;
    return true;
}

static inline uint8_t z7_shoulder_sum(const uint8_t *f)
{
    uint8_t sum = 0;
    for (unsigned i = 0; i < 256; i++) {
        sum += f[i];
    }
    return sum;
}

/* Common wire checks: byte sum 255 mod 256 and trailer 252 >= 253 > 0. */
static inline bool z7_shoulder_wire_ok(const uint8_t *f)
{
    return z7_shoulder_sum(f) == 255 && f[252] >= f[253] && f[253] > 0;
}

/* Upstream contract: tag-4 / 112-byte channel-8 snapshot only. */
static inline bool z7_shoulder_snapshot(const uint8_t *f)
{
    return f[0] == 8 && f[2] == 112 && f[3] == 0 && f[8] == 4 &&
           z7_shoulder_wire_ok(f);
}

/* Z 7II port: any well-formed channel-8 top-display frame, tag 1 (20 bytes)
 * or tag 4 (112 bytes). Returns the tag, or 0. */
static inline unsigned z7_shoulder_top_frame(const uint8_t *f)
{
    unsigned length = f[2] | f[3] << 8;
    if (f[0] != 8 || !z7_shoulder_wire_ok(f)) {
        return 0;
    }
    if ((f[8] == 4 && length == 112) || (f[8] == 1 && length == 20)) {
        return f[8];
    }
    return 0;
}

static inline bool z7_shoulder_word(Z7ShoulderObserver *o, unsigned spi,
                                    unsigned bits, uint16_t word, int64_t now)
{
    return z7_shoulder_push(o, spi, bits, word, now) &&
           z7_shoulder_snapshot(o->frame);
}
#endif
