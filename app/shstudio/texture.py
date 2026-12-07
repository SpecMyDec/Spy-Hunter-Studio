"""vkDMATexture: PS2 GS-ready textures (PSMT8 / PSMT4 / PSMCT32 / PSMCT16)."""
import struct
from . import vk

PSM_NAMES = {0x00: 'CT32', 0x01: 'CT24', 0x02: 'CT16', 0x13: 'T8', 0x14: 'T4'}
BPP = {0x00: 32, 0x01: 24, 0x02: 16, 0x13: 8, 0x14: 4}


class Texture:
    pass


def _levels_size(w, h, bpp, n):
    tot, sizes = 0, []
    for _ in range(n):
        s = w * h * bpp // 8
        sizes.append((w, h, s)); tot += s
        w, h = max(1, w // 2), max(1, h // 2)
    return tot, sizes


def parse(d, ob, end=None):
    """Parse a top-level vkDMATexture object. Returns Texture or raises ValueError.
    end: where its pixels end, when known (a lone texture with no trailing path: guessing
    the trailer there can take the last pixel bytes for one)."""
    p = ob.data_off
    b = d
    t = Texture()
    t.obj = ob
    t.name = ob.name
    t.w, t.h = struct.unpack_from('<HH', b, p + 11)
    t.psm = b[p + 15]
    if t.psm not in BPP:
        raise ValueError(f'unknown psm {t.psm:#x}')
    paletted = t.psm in (0x13, 0x14)
    if end is None:
        end = vk.trailer_start(d, ob)
    # locate the clut / level block: scan for u16 1 [u16 1 clutpsm clutsize] u8 nlev
    ncol = 256 if t.psm == 0x13 else 16
    found = None
    for q in range(p + 16, min(p + 80, end)):
        if b[q:q + 2] != b'\x01\x00':
            continue
        if paletted:
            if b[q + 2:q + 4] != b'\x01\x00':
                continue
            cpsm, csize = struct.unpack_from('<HH', b, q + 4)
            if cpsm not in (0, 2) or csize != ncol * (4 if cpsm == 0 else 2):
                continue
            lv = q + 8 + csize
        else:
            cpsm = csize = None
            lv = q + 2
        n = b[lv]
        if not 1 <= n <= 12:
            continue
        tot, sizes = _levels_size(t.w, t.h, BPP[t.psm], n)
        if lv + 1 + tot == end:
            found = (q, cpsm, csize, lv, n, sizes)
            break
    if not found:
        raise ValueError('texture layout not recognised')
    q, t.clut_psm, csize, lv, t.nlevels, sizes = found
    t.clut_off = q + 8 if paletted else None
    t.clut_size = csize
    t.levels = []
    o = lv + 1
    for (w, h, s) in sizes:
        t.levels.append((w, h, o, s)); o += s
    t.hdr_flags = b[p + 16:p + 22]
    return t


def _clut_rgba(raw, psm, ncol):
    out = []
    if psm == 0:
        for i in range(ncol):
            r, g, bb, a = raw[i*4:i*4+4]
            out.append((r, g, bb, min(255, a * 2)))
    else:
        for i in range(ncol):
            v = raw[i*2] | raw[i*2+1] << 8
            out.append(((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3, 255 if v & 0x8000 else 0))
    if ncol == 256:   # CSM1 storage order: swap entries 8-15 <-> 16-23 in each block of 32
        out = [out[_csm1(i)] for i in range(256)]
    return out


def _csm1(i):
    return (i & ~0x18) | ((i & 0x08) << 1) | ((i & 0x10) >> 1)


def to_rgba(d, t, level=0):
    """Return (w, h, bytes RGBA8888) for a level."""
    w, h, o, s = t.levels[level]
    raw = d[o:o + s]
    px = bytearray(w * h * 4)
    if t.psm in (0x13, 0x14):
        ncol = 256 if t.psm == 0x13 else 16
        pal = _clut_rgba(d[t.clut_off:t.clut_off + t.clut_size], t.clut_psm, ncol)
        if t.psm == 0x13:
            idx = raw
        else:
            idx = bytearray(w * h)
            for i, v in enumerate(raw):
                idx[2*i] = v & 15; idx[2*i+1] = v >> 4
        for i, c in enumerate(idx):
            px[i*4:i*4+4] = bytes(pal[c])
    elif t.psm == 0x00:
        for i in range(w * h):
            r, g, bb, a = raw[i*4:i*4+4]
            px[i*4:i*4+4] = bytes((r, g, bb, min(255, a * 2)))
    elif t.psm == 0x02:
        for i in range(w * h):
            v = raw[i*2] | raw[i*2+1] << 8
            px[i*4:i*4+4] = bytes(((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3, 255 if v & 0x8000 else 0))
    else:
        raise ValueError('psm not supported for decode')
    return w, h, bytes(px)


def textures(d):
    out, bad = [], []
    for ob in vk.objects(d):
        if ob.cls == 'vkDMATexture' and ob.data_off:
            try:
                out.append(parse(d, ob))
            except ValueError as e:
                bad.append((ob, str(e)))
    return out, bad


# ---------------------------------------------------------------- export / import

def to_image(d, t, level=0):
    """PIL RGBA image, flipped upright (the game stores rows bottom-up)."""
    from PIL import Image
    w, h, px = to_rgba(d, t, level)
    return Image.frombytes('RGBA', (w, h), px).transpose(Image.FLIP_TOP_BOTTOM)


def _nearest(px, pal):
    """px: (N,4) uint8, pal: (K,4) uint8 -> (N,) indices, chunked."""
    import numpy as np
    out = np.empty(len(px), dtype=np.uint8)
    palf = pal.astype(np.int32)
    for s in range(0, len(px), 16384):
        c = px[s:s + 16384].astype(np.int32)
        dist = ((c[:, None, :] - palf[None, :, :]) ** 2).sum(axis=2)
        out[s:s + 16384] = dist.argmin(axis=1)
    return out


def encode(d, t, img):
    """Encode PIL image `img` into texture t. Returns list of (offset, bytes)
    patches that keep the archive the same size. The image is resized to the
    texture's size if it differs."""
    import numpy as np
    from PIL import Image
    img = img.convert('RGBA')
    if img.size != (t.w, t.h):
        img = img.resize((t.w, t.h), Image.LANCZOS)
    img = img.transpose(Image.FLIP_TOP_BOTTOM)
    mips = [img]
    for (w, h, o, s) in t.levels[1:]:
        mips.append(img.resize((w, h), Image.LANCZOS))
    patches = []
    if t.psm in (0x13, 0x14):
        ncol = 256 if t.psm == 0x13 else 16
        q = img.quantize(colors=ncol, method=Image.Quantize.FASTOCTREE)
        palraw = q.getpalette('RGBA') or []
        pal = np.zeros((ncol, 4), dtype=np.uint8)
        pr = np.frombuffer(bytes(palraw[:ncol * 4]), dtype=np.uint8).reshape(-1, 4)
        pal[:len(pr)] = pr
        # store the palette (CSM1 order, PS2 alpha 0..128 / 1555)
        if t.clut_psm == 0:
            raw = bytearray(ncol * 4)
            for i in range(ncol):
                j = _csm1(i) if ncol == 256 else i
                r, g, b, a = pal[i]
                raw[j*4:j*4+4] = bytes((r, g, b, (int(a) + 1) // 2))
        else:
            raw = bytearray(ncol * 2)
            for i in range(ncol):
                j = _csm1(i) if ncol == 256 else i
                r, g, b, a = (int(v) for v in pal[i])
                v = (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10) | (0x8000 if a >= 128 else 0)
                raw[j*2:j*2+2] = struct.pack('<H', v)
        patches.append((t.clut_off, bytes(raw)))
        for (w, h, o, s), m in zip(t.levels, mips):
            px = np.frombuffer(m.tobytes(), dtype=np.uint8).reshape(-1, 4)
            idx = _nearest(px, pal)
            if t.psm == 0x14:
                idx = (idx[0::2] & 15) | ((idx[1::2] & 15) << 4)
            patches.append((o, idx.astype(np.uint8).tobytes()))
    elif t.psm == 0x00:
        for (w, h, o, s), m in zip(t.levels, mips):
            px = np.frombuffer(m.tobytes(), dtype=np.uint8).reshape(-1, 4).copy()
            px[:, 3] = (px[:, 3].astype(np.int32) + 1) // 2
            patches.append((o, px.tobytes()))
    elif t.psm == 0x02:
        for (w, h, o, s), m in zip(t.levels, mips):
            px = np.frombuffer(m.tobytes(), dtype=np.uint8).reshape(-1, 4).astype(np.uint32)
            v = (px[:, 0] >> 3) | ((px[:, 1] >> 3) << 5) | ((px[:, 2] >> 3) << 10) | np.where(px[:, 3] >= 128, 0x8000, 0)
            patches.append((o, v.astype('<u2').tobytes()))
    else:
        raise ValueError('This texture format cannot be imported yet')
    for o, b in patches:
        assert len(b) == len(d[o:o + len(b)])
    return patches


def apply_patches(d, patches):
    b = bytearray(d)
    for o, p in patches:
        b[o:o + len(p)] = p
    return bytes(b)
