/* Spy Hunter Studio audio helper: Paradigm MC3 ("MPC3") 3-bit ADPCM decode/encode.
 *
 * Decoder follows vgmstream's mpc3_decoder.c (algorithm by daemon1, verified there
 * against LIBASPS2.IRX). Stream layout (one block, as every shipped file uses):
 *   u32 block header: per channel 16 bits (ch0 low, ch1 high):
 *       bits 0..5 = step index, bits 6..15 = initial history (low 6 bits zero)
 *   then nsub rows of one u32 per channel; each u32 = 10 x 3-bit codes
 *   (sample i in bits 3i..3i+2: bits 0-1 index, bit 2 sign) + 2-bit mode (bits 30-31)
 *
 * Build: cl /O2 /LD shaudio.c /Fe:shaudio.dll   (Windows)
 *        cc -O2 -shared -fPIC shaudio.c -o libshaudio.so   (Linux; see build.sh)
 */
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

static const int step_indexes[4] = { 5, 1, -1, -3 };
#include "mc3_tables.h"   /* static const uint16_t step_sizes[4][4][64] */

/* data = block stream (header u32 + rows), interleave = sub-blocks per block,
 * nsub = total sub-blocks per channel, out = nsub*10*ch int16 interleaved */
EXPORT int mc3_decode(const uint8_t *data, int64_t size, int nsub, int interleave, int ch, int16_t *out)
{
    int64_t block_bytes = (int64_t)interleave * 4 * ch + 4;
    int done = 0;
    int64_t boff = 0;
    while (done < nsub) {
        int rows = nsub - done < interleave ? nsub - done : interleave;
        if (boff + 4 + (int64_t)rows * 4 * ch > size) return -1;
        uint32_t hdr = (uint32_t)data[boff] | ((uint32_t)data[boff + 1] << 8) |
                       ((uint32_t)data[boff + 2] << 16) | ((uint32_t)data[boff + 3] << 24);
        for (int c = 0; c < ch; c++) {
            uint32_t h = (hdr >> (16 * c)) & 0xffff;
            int step = h & 0x3f;
            int32_t hist = (int32_t)(h & 0xffc0);
            if (hist > 0x7fff) hist -= 0x10000;
            for (int r = 0; r < rows; r++) {
                const uint8_t *p = data + boff + 4 + ((int64_t)r * ch + c) * 4;
                uint32_t sb = (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
                int mode = (sb >> 30) & 3;
                for (int i = 0; i < 10; i++) {
                    int code = (sb >> (3 * i)) & 7;
                    int index = code & 3;
                    int diff = step_sizes[mode][index][step];
                    if (code & 4) hist += diff; else hist += -1 - diff;
                    step += step_indexes[index];
                    if (step < 0) step = 0; else if (step > 63) step = 63;
                    int32_t v = hist;
                    out[((int64_t)(done + r) * 10 + i) * ch + c] = (int16_t)(v > 32767 ? 32767 : (v < -32768 ? -32768 : v));
                }
            }
        }
        done += rows;
        boff += block_bytes;
    }
    return 0;
}

/* One channel of one sub-block: best mode + codes for 10 samples from state (hist, step).
 * Greedy per sample within each mode, 2-sample lookahead on the choice. */
static int64_t try_mode(const int16_t *x, int xstride, int mode, int32_t hist, int step,
                        uint32_t *codes_out, int32_t *hist_out, int *step_out)
{
    int64_t err = 0;
    uint32_t codes = 0;
    for (int i = 0; i < 10; i++) {
        int32_t target = x[i * xstride];
        int32_t target2 = i < 9 ? x[(i + 1) * xstride] : target;
        int best = 0; int64_t best_e = -1; int32_t best_h = hist; int best_s = step;
        for (int code = 0; code < 8; code++) {
            int index = code & 3;
            int diff = step_sizes[mode][index][step];
            int32_t h = (code & 4) ? hist + diff : hist - 1 - diff;
            if (h > 32767 || h < -32768) continue;
            int s = step + step_indexes[index];
            if (s < 0) s = 0; else if (s > 63) s = 63;
            int64_t e = (int64_t)(target - h) * (target - h);
            /* lookahead: best reachable error on the next sample from this state */
            int64_t e2 = -1;
            for (int c2 = 0; c2 < 8; c2++) {
                int d2 = step_sizes[mode][c2 & 3][s];
                int32_t h2 = (c2 & 4) ? h + d2 : h - 1 - d2;
                int64_t q = (int64_t)(target2 - h2) * (target2 - h2);
                if (e2 < 0 || q < e2) e2 = q;
            }
            int64_t tot = e + e2 / 2;
            if (best_e < 0 || tot < best_e) { best_e = tot; best = code; best_h = h; best_s = s; }
        }
        codes |= (uint32_t)best << (3 * i);
        err += (int64_t)(target - best_h) * (target - best_h);
        hist = best_h; step = best_s;
    }
    *codes_out = codes | ((uint32_t)mode << 30);
    *hist_out = hist; *step_out = step;
    return err;
}

/* in = nsamp*ch int16 interleaved (nsamp a multiple of 10); out = 4 + nsamp/10*4*ch bytes */
EXPORT int mc3_encode(const int16_t *in, int nsamp, int ch, uint8_t *out)
{
    int nsub = nsamp / 10;
    uint32_t hdr = 0;
    int32_t hist[2]; int step[2];
    for (int c = 0; c < ch; c++) {
        int32_t h0 = in[c] & 0xffc0;
        if (h0 > 0x7fff) h0 -= 0x10000;
        hist[c] = h0;
        step[c] = 0;
        hdr |= ((uint32_t)((uint16_t)(in[c] & 0xffc0) | 0)) << (16 * c);
    }
    out[0] = hdr & 0xff; out[1] = (hdr >> 8) & 0xff; out[2] = (hdr >> 16) & 0xff; out[3] = (hdr >> 24) & 0xff;
    for (int r = 0; r < nsub; r++) {
        for (int c = 0; c < ch; c++) {
            const int16_t *x = in + (int64_t)r * 10 * ch + c;
            int64_t best_e = -1; uint32_t best_codes = 0; int32_t bh = 0; int bs = 0;
            for (int mode = 0; mode < 4; mode++) {
                uint32_t codes; int32_t h; int s;
                int64_t e = try_mode(x, ch, mode, hist[c], step[c], &codes, &h, &s);
                if (best_e < 0 || e < best_e) { best_e = e; best_codes = codes; bh = h; bs = s; }
            }
            hist[c] = bh; step[c] = bs;
            uint8_t *p = out + 4 + ((int64_t)r * ch + c) * 4;
            p[0] = best_codes & 0xff; p[1] = (best_codes >> 8) & 0xff;
            p[2] = (best_codes >> 16) & 0xff; p[3] = (best_codes >> 24) & 0xff;
        }
    }
    return 0;
}
