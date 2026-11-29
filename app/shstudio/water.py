"""Water (.WTR): a vkGroup with one vkWaterGeom per water body.

vkWaterGeom data (after 'vkWaterGeom\\0', u32 version, u32 0, 14 bytes):
    u32 W, u32 H, f32 rgba[4], f32 matrix[16] (rows, translation last),
    W*H bytes mask (1 = water), row-major with rows along local +Y.
Cells are 16 x 16 units from the local origin; the surface is local z = 0.
"""
import re
import struct

import numpy as np

CELL = 16.0


def parse(d):
    out = []
    for m in re.finditer(rb'vkWaterGeom\x00', d):
        o = m.end() + 4 + 4 + 14
        W, H = struct.unpack_from('<II', d, o)
        col = struct.unpack_from('<4f', d, o + 8)
        M = struct.unpack_from('<16f', d, o + 24)
        mo = o + 24 + 64
        mask = np.frombuffer(d, np.uint8, W * H, mo).reshape(H, W)
        out.append({'W': W, 'H': H, 'color': list(col), 'm': list(M), 'mask_off': mo, 'mask': mask})
    return out


def set_mask(d, index, mask):
    ws = parse(d)
    w = ws[index]
    mask = np.asarray(mask, np.uint8).reshape(w['H'], w['W'])
    b = bytearray(d)
    b[w['mask_off']:w['mask_off'] + w['W'] * w['H']] = (mask > 0).astype(np.uint8).tobytes()
    return bytes(b)
