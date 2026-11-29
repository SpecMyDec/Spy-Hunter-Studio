"""Full-screen images (vkImage *.vki): loading screens, menu loading, logo/legal.

class data (after the object header and the image name):
    00 01 00 00 00 00 01 00, u16 width (640), u16 height (448), u16 planes (4),
    01 00 00 80, 11 00                                  (kept as they are)
    then run-length pairs (u8 count 1..255, u8 value) covering the planes one
    after another: R, G, B, A, each width x height, rows BOTTOM to top (seen in
    game: an image written top-down showed upside down).
Every shipped image re-encodes byte-exact with runs capped at 255, so this is
the game's own encoder.
"""
import io
import struct

import numpy as np

from . import vk, vkstream

# the biggest pixel data the game ships (menu_logoscreen.vki in INTRO.PCK); a
# replacement is kept at or under this so it fits wherever the game loads it
MAX_DATA = 780340

SCREENS = {     # disc file -> what it is (from the pictures themselves)
    'DATA/LOADING.VKI': 'Mission loading screen',
    'DATA/SPYLOAD.VKI': 'Two-player loading screen (Spy² Head to Head)',
    'DATA/CHLOAD.VKI': 'Mode loading screen: Chicken Hunter',
    'DATA/GLBLOAD.VKI': 'Mode loading screen: Globe Trotter',
    'DATA/KNGLOAD.VKI': 'Mode loading screen: King (Chicken Hunter art)',
    'DATA/MLOAD.VKI': 'Menu loading screen',
    'DATA/RESET.VKI': 'Menu loading screen (second copy)',
}


def find(d):
    """[(object index, Obj)] of vkImage objects in archive bytes d."""
    return [(i, ob) for i, ob in enumerate(vk.objects(d)) if ob.cls == 'vkImage']


def _layout(d, ob):
    p = ob.data_off
    w, h, planes = struct.unpack_from('<HHH', d, p + 8)
    return p, w, h, planes


def decode(d, ob):
    """-> RGBA uint8 array (h, w, 4) and the end offset of the pixel data."""
    p, w, h, planes = _layout(d, ob)
    n_total = w * h * planes
    o = p + 20
    out = np.zeros(n_total, np.uint8)
    n = 0
    end = ob.end
    while n < n_total and o + 1 < end:
        c, v = d[o], d[o + 1]
        o += 2
        out[n:n + c] = v
        n += c
    pl = out.reshape(planes, h, w)
    if planes == 3:
        pl = np.concatenate([pl, np.full((1, h, w), 255, np.uint8)])
    return np.moveaxis(pl, 0, -1)[::-1], o


def rle(flat):
    """Run-length pairs, runs capped at 255 (vectorised)."""
    flat = np.asarray(flat, np.uint8)
    n = len(flat)
    if not n:
        return b''
    change = np.flatnonzero(np.diff(flat)) + 1
    starts = np.r_[0, change]
    lens = np.diff(np.r_[starts, n])
    vals = flat[starts]
    reps = (lens + 254) // 255
    counts = np.full(int(reps.sum()), 255, np.int64)
    ends = np.cumsum(reps) - 1
    counts[ends] = lens - (reps - 1) * 255
    out = np.empty(len(counts) * 2, np.uint8)
    out[0::2] = counts
    out[1::2] = np.repeat(vals, reps)
    return out.tobytes()


def encode_pixels(rgba, planes=4):
    pl = np.moveaxis(np.asarray(rgba, np.uint8)[::-1], -1, 0)[:planes]
    return rle(pl.reshape(-1))


def fit_image(img, w=640, h=448, mode='fill'):
    """PIL image -> RGBA (h, w, 4). mode: fill (crop to cover), fit (letterbox in
    black), stretch."""
    from PIL import Image
    img = img.convert('RGBA')
    if mode == 'stretch':
        return np.asarray(img.resize((w, h), Image.LANCZOS))
    sx, sy = w / img.width, h / img.height
    s = max(sx, sy) if mode == 'fill' else min(sx, sy)
    nw, nh = max(1, round(img.width * s)), max(1, round(img.height * s))
    r = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new('RGBA', (w, h), (0, 0, 0, 255))
    canvas.paste(r, ((w - nw) // 2, (h - nh) // 2), r)
    return np.asarray(canvas)


def shrink_to_fit(rgba, limit=MAX_DATA):
    """Encode; if the data is over limit, reduce colour detail (fewer levels per
    channel, which makes longer runs) until it fits. -> (bytes, levels used or None)"""
    data = encode_pixels(rgba)
    if len(data) <= limit:
        return data, None
    x = np.asarray(rgba, np.int32)
    for step in (4, 8, 12, 16, 24, 32, 48, 64):
        q = x.copy()
        q[..., :3] = np.clip((q[..., :3] + step // 2) // step * step, 0, 255)
        q[..., 3] = 255
        data = encode_pixels(q.astype(np.uint8))
        if len(data) <= limit:
            return data, 256 // step
    raise ValueError('The picture is too detailed to fit even with reduced colours')


def replace(d, ob, rgba, limit=MAX_DATA):
    """Archive/file bytes with this image's pixels replaced. -> (bytes, levels or None)"""
    p, w, h, planes = _layout(d, ob)
    if rgba.shape[:2] != (h, w):
        raise ValueError(f'image must be {w}x{h}')
    _, end = decode(d, ob)
    data, levels = shrink_to_fit(rgba, limit)
    return d[:p + 20] + data + d[end:], levels


def to_png(rgba):
    from PIL import Image
    bio = io.BytesIO()
    Image.fromarray(np.asarray(rgba, np.uint8)[..., :3]).save(bio, 'PNG')
    return bio.getvalue()


def list_screens(read):
    """read(disc path) -> bytes. -> [{path, index, name, label}]"""
    out = []
    for path, label in SCREENS.items():
        d = read(path)
        for i, ob in find(d):
            out.append({'path': path, 'index': i, 'name': ob.name, 'label': label})
    d = read('DATA/INTRO.PCK')
    for i, ob in find(d):
        lab = {'menu_logoscreen.vki': 'Title / logo screen', 'legal_screen.vki': 'Legal screen'}.get(ob.name, ob.name)
        out.append({'path': 'DATA/INTRO.PCK', 'index': i, 'name': ob.name, 'label': lab})
    return out
