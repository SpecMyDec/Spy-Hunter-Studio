"""PS2 IPU movies (MOVIES/MBACK.IPU, the menu background): read and make them.

File: 'ipum', u32 size (file length - 8), u16 width, u16 height, u32 frame count, then
the frames, each ending with the start code 00 00 01 B0; the file ends with 00 00 01 B1.

A frame is what the PS2's IPU decodes with one BDEC run (FFmpeg's ipu decoder follows
the same layout): a flags byte (0x80 = MPEG-1 blocks, 0x40 = non-linear quantiser,
0x20 = intra VLC table B.15, 0x10 = alternate scan, 0x04 = a DCT-type bit per
macroblock, bits 0-1 = intra DC precision), then every 16x16 macroblock in raster order:
an address increment bit '1' (not before the first), the type ('1' = intra, '01' =
intra with a new 5-bit quantiser), and six intra blocks (4 luma, Cb, Cr) coded as in
MPEG-2 intra pictures; the DC predictors (Y, Cb, Cr) start at 128 and are never reset
inside a frame; the quantiser starts at 1. The game's own file uses flags 0x20 (MPEG-2
blocks, table B.15, zigzag, 8-bit DC, linear quantiser), which is what encode() writes.
"""
import os
import shutil
import struct
import subprocess
import tempfile

import numpy as np

from . import mpegvlc

END_FRAME = b'\0\0\1\xb0'
END_FILE = b'\0\0\1\xb1'
FLAGS = 0x20

# the MPEG default intra quantiser matrix and the zigzag order
W = np.array([[8, 16, 19, 22, 26, 27, 29, 34], [16, 16, 22, 24, 27, 29, 34, 37],
              [19, 22, 26, 27, 29, 34, 34, 38], [22, 22, 26, 27, 29, 34, 37, 40],
              [22, 26, 27, 29, 32, 35, 40, 48], [26, 27, 29, 32, 35, 40, 48, 58],
              [26, 27, 29, 34, 38, 46, 56, 69], [27, 29, 35, 38, 46, 56, 69, 83]], np.float64)
ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27,
          20, 13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58,
          59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63]
_C = np.array([[np.sqrt((1 if k == 0 else 2) / 8) * np.cos((2 * n + 1) * k * np.pi / 16) for n in range(8)]
               for k in range(8)])                       # orthonormal DCT-II (= MPEG's scaling)
_AC = mpegvlc.table(mpegvlc.MPEG2)
_BITS = {}


def _b(code, n):
    k = (code, n)
    s = _BITS.get(k)
    if s is None:
        s = _BITS[k] = format(code, f'0{n}b') if n else ''
    return s


def info(d):
    if d[:4] != b'ipum':
        raise ValueError('not an IPU movie')
    size, w, h, n = struct.unpack_from('<IHHI', d, 4)
    return {'bytes': len(d), 'width': w, 'height': h, 'frames': n, 'flags': d[16] if len(d) > 16 else None}


def _blocks(plane):
    """(H/8, W/8, 8, 8) blocks of a plane."""
    h, w = plane.shape
    return plane.reshape(h // 8, 8, w // 8, 8).transpose(0, 2, 1, 3)


def _quantise(plane, qs):
    """Quantised coefficients (zigzag order) of every 8x8 block: DC = F/8, AC =
    16F / (W * quantiser_scale)."""
    B = _blocks(plane.astype(np.float64))
    F = _C @ B @ _C.T
    Q = np.empty_like(F)
    Q[..., 0, 0] = np.round(F[..., 0, 0] / 8)
    ac = np.round(16 * F / (W * qs))
    ac[..., 0, 0] = 0
    Q = ac
    Q[..., 0, 0] = np.clip(np.round(F[..., 0, 0] / 8), 0, 255)
    Q = np.clip(Q, -2047, 2047).astype(np.int32)
    return Q.reshape(Q.shape[0], Q.shape[1], 64)[..., ZIGZAG]


def _block_bits(out, coefs, dc_diff, chroma):
    # DC: size code, then the difference in `size` bits (negative: diff + 2^size - 1)
    a = abs(dc_diff)
    size = a.bit_length()
    code = (mpegvlc.DC_CHROMA if chroma else mpegvlc.DC_LUM)[size]
    out.append(_b(*code))
    if size:
        out.append(_b(dc_diff if dc_diff > 0 else dc_diff + (1 << size) - 1, size))
    run = 0
    for k in range(1, 64):
        v = coefs[k]
        if v == 0:
            run += 1
            continue
        lv = -v if v < 0 else v
        c = _AC.get((run, lv))
        if c is not None:
            out.append(_b(*c))
            out.append('1' if v < 0 else '0')
        else:                                   # escape: 6-bit run, 12-bit level
            out.append('000001')
            out.append(_b(run, 6))
            out.append(_b(v & 0xfff, 12))
        run = 0
    out.append('0110')                          # end of block (table B.15)


def encode_frame(y, u, v, q=4):
    """One IPU frame from 4:2:0 planes (Y: H x W, U/V: H/2 x W/2, uint8; W and H
    multiples of 16), quantiser code q (1-31, linear scale 2q)."""
    qs = 2 * q
    Y, U, V = _quantise(y, qs), _quantise(u, qs), _quantise(v, qs)
    mh, mw = y.shape[0] // 16, y.shape[1] // 16
    out = [_b(FLAGS, 8)]
    pred = [128, 128, 128]
    for my in range(mh):
        for mx in range(mw):
            if my or mx:
                out.append('1')                          # address increment
                out.append('1')                          # intra
            else:
                out.append('01' + _b(q, 5))              # intra, quantiser q
            blocks = ((Y[2 * my, 2 * mx], 0), (Y[2 * my, 2 * mx + 1], 0), (Y[2 * my + 1, 2 * mx], 0),
                      (Y[2 * my + 1, 2 * mx + 1], 0), (U[my, mx], 1), (V[my, mx], 2))
            for c, comp in blocks:
                dc = int(c[0])
                _block_bits(out, c.tolist(), dc - pred[comp], comp > 0)
                pred[comp] = dc
    s = ''.join(out)
    s += '0' * (-len(s) % 8)
    return int(s, 2).to_bytes(len(s) // 8, 'big') + END_FRAME


def build(frames, width, height):
    body = b''.join(frames) + END_FILE
    return b'ipum' + struct.pack('<IHHI', 8 + len(body), width, height, len(frames)) + body


def encode(src, ffmpeg, width=640, height=448, fps=25, q=4, seconds=None, progress=None):
    """Any video -> IPU bytes: fitted into width x height (black bars keep its shape),
    `fps` frames a second, every frame a still picture (IPU has no motion)."""
    vf = (f'scale={width}:{height}:force_original_aspect_ratio=decrease,'
          f'pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p')
    cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-i', src]
    if seconds:
        cmd += ['-t', str(seconds)]
    cmd += ['-an', '-vf', vf, '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-']
    r = subprocess.run(cmd, capture_output=True, creationflags=0x08000000 if os.name == 'nt' else 0)
    if r.returncode or not r.stdout:
        raise ValueError('ffmpeg could not read the video: ' + (r.stderr.decode('utf-8', 'replace').strip().splitlines() or ['?'])[-1])
    fsz = width * height * 3 // 2
    raw = np.frombuffer(r.stdout, np.uint8)
    n = len(raw) // fsz
    frames = []
    for i in range(n):
        f = raw[i * fsz:(i + 1) * fsz]
        y = f[:width * height].reshape(height, width)
        u = f[width * height:width * height * 5 // 4].reshape(height // 2, width // 2)
        v = f[width * height * 5 // 4:].reshape(height // 2, width // 2)
        frames.append(encode_frame(y, u, v, q))
        if progress:
            progress(i + 1, n)
    return build(frames, width, height)
