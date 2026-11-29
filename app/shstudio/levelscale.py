"""Resize a whole level (e.g. x2) about a pivot, keeping everything in its place.

What moves together (uniform scale S about the pivot):
* world geometry (vkTrack in XX.PCK) - collision trees rebuilt by LevelEdit
* water: every vkWaterGeom in XX.WTR and the copy in XX.PCK's vkGroup. Cells stay 16
  units, so the grid is upsampled (W, H x factor, mask spread) and the origin moved
* props: every vkModelRef in the *_ext models of XXD.PCK (position and size)
* OBJECTS / MPOBJS: every ...XYZ point (spawns, triggers, gates), and the sizes
  Depth, Height, Distance, Radius; speeds, velocities and effect Scale stay
* the AI track (XX.AI): each lineSplineNode = f32 length, u16 n, n x (xyz, dir xyz,
  distance to next point), u16 m, m x (left xyz, right xyz, f32) road edges in
  centimetres (x100). Positions, lengths and edges scale; directions stay. Dense lines
  (one point per unit of length, no edges) are resampled back to 1-unit spacing, so the
  file can grow; the .AI file is a plain stream with no offsets.
"""
import math
import re
import struct

import numpy as np

from . import leveledit, models, objtxt, water

SIZE_KEYS = ('Depth', 'Height', 'Distance', 'Radius')


def matrix(f, pivot):
    """Row-vector 4x4: p' = pivot + (p - pivot) * f"""
    px, py, pz = pivot
    M = np.eye(4) * f
    M[3, 3] = 1
    M[3, :3] = [px * (1 - f), py * (1 - f), pz * (1 - f)]
    return M


def _sp(v, f, c):
    return c + (v - c) * f


# ---------------------------------------------------------------- objects text
def scale_objects(text, f, pivot):
    of = objtxt.parse(text)
    for b in of.blocks:
        for fld in b.fields:
            k, v = fld[0], fld[1]
            if k.endswith('XYZ'):
                parts = v.split()
                try:
                    vals = [float(x) for x in parts[:3]]
                except ValueError:
                    continue
                vals = [_sp(vals[i], f, pivot[i]) for i in range(len(vals))]
                fld[1] = ' '.join(f'{x:.6f}' for x in vals + [float(x) for x in parts[3:]])
            elif k in SIZE_KEYS:
                try:
                    fld[1] = f'{float(v) * f:.6f}'
                except ValueError:
                    pass
    return objtxt.write(of)


# ---------------------------------------------------------------- AI track
def _spline_at(d, p):
    """Point count of a real lineSplineNode whose data starts at p, else 0. The same names
    are also written as references inside the track nodes; those fail this check (every
    point must be finite, inside the world, with a unit direction and a sane step)."""
    if p + 6 > len(d):
        return 0
    n = struct.unpack_from('<H', d, p + 4)[0]
    if not 0 < n < 20000 or p + 6 + n * 28 > len(d):          # the last line ends the file
        return 0
    P = np.frombuffer(d, '<f4', count=n * 7, offset=p + 6).reshape(n, 7).astype(np.float64)
    with np.errstate(all='ignore'):
        if not np.isfinite(P).all() or (np.abs(P[:, :3]) > 1e6).any():
            return 0
        nr = np.linalg.norm(P[:, 3:6], axis=1)
        if (np.abs(nr - 1) > 0.05).any() or (P[:, 6] < 0).any() or (P[:, 6] > 1e5).any():
            return 0
    return n


def _is_dense(d, p):
    """Some lines (GE1...) hold one point per unit of length (n = round(length) + 1)."""
    L = struct.unpack_from('<f', d, p)[0]
    n = struct.unpack_from('<H', d, p + 4)[0]
    if not (n > 3 and abs(n - (round(L) + 1)) <= 1):
        return False
    e = p + 6 + n * 28
    return e + 2 <= len(d) and struct.unpack_from('<H', d, e)[0] == 0     # no road edges after


def _resample_dense(d, p, f, pivot):
    """Scale a dense line and put its points back 1 unit apart. Returns (new bytes, old end)."""
    n = struct.unpack_from('<H', d, p + 4)[0]
    P = np.array([struct.unpack_from('<7f', d, p + 6 + i * 28) for i in range(n)], np.float64)
    xyz = (P[:, :3] - pivot) * f + pivot
    seg = np.linalg.norm(np.diff(xyz, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    L = float(cum[-1])
    N = min(65535, int(round(L)) + 1)
    s = np.minimum(np.arange(N, dtype=np.float64), L)
    s[-1] = L
    out_xyz = np.stack([np.interp(s, cum, xyz[:, k]) for k in range(3)], 1)
    dirs = np.stack([np.interp(s, cum, P[:, 3 + k]) for k in range(3)], 1)
    nrm = np.linalg.norm(dirs, axis=1, keepdims=True)
    dirs = np.where(nrm > 1e-9, dirs / np.maximum(nrm, 1e-9), P[0, 3:6])
    w = np.concatenate([np.diff(s), [P[-1, 6] * f]])
    e = p + 6 + n * 28
    mm = struct.unpack_from('<H', d, e)[0] if e + 2 <= len(d) else 0
    body = struct.pack('<fH', L, N) + b''.join(
        struct.pack('<7f', *out_xyz[i], *dirs[i], w[i]) for i in range(N))
    return body, e, mm


def _key_block(d, name_start, length):
    """The level-intro camera keys the game reads just before a line (ShLevel::initSplines):
    u16 n, f32 start, f32 end (frames), n x (f32 seconds, f32 distance along the line that
    follows), then the line's u16 name length and name. Returns (offset, n) or None."""
    end = name_start - 2
    for n in range(1, 32):
        s = end - 10 - 8 * n
        if s < 0:
            break
        if struct.unpack_from('<H', d, s)[0] != n:
            continue
        K = np.array(struct.unpack_from(f'<{2 * n}f', d, s + 10), np.float64).reshape(n, 2)
        t0, t1 = struct.unpack_from('<2f', d, s + 2)
        with np.errstate(all='ignore'):
            if not (np.isfinite(K).all() and 0 <= t0 <= t1 < 1e5):
                continue
            if (np.diff(K[:, 0]) < -1e-4).any() or (K[:, 1] < -1).any() or (K[:, 1] > length * 1.02 + 1).any():
                continue
            if n < 2 or abs(K[-1, 1] - length) > 0.02 * length + 2:     # the last key ends the line
                continue
        return s, n
    return None


def first_length(d):
    """Length of the first real line in an .AI file (used to tell the level's size)."""
    for m in re.finditer(rb'lineSplineNode[0-9a-zA-Z_]*\x00', d):
        if _spline_at(d, m.end()):
            return struct.unpack_from('<f', d, m.end())[0]
    return 0.0


def scale_ai(d, f, pivot):
    b = bytearray(d)
    n_spl = 0
    dense = []
    # intro camera keys: distances along their line scale with it
    keys = set()
    for m in re.finditer(rb'lineSplineNode[0-9a-zA-Z_]*\x00', d):
        if not _spline_at(d, m.end()):
            continue
        kb = _key_block(d, m.start(), struct.unpack_from('<f', d, m.end())[0])
        if kb:
            s, n = kb
            keys.add(s)
            for i in range(n):
                o = s + 10 + 8 * i + 4
                struct.pack_into('<f', b, o, struct.unpack_from('<f', d, o)[0] * f)
    for m in re.finditer(rb'lineSplineNode[0-9a-zA-Z_]*\x00', d):
        p = m.end()
        n = _spline_at(d, p)
        if not n:
            continue                    # a reference to a line, not the line itself
        if _is_dense(d, p):
            dense.append(p)
            n_spl += 1
            continue
        e = p + 6 + n * 28
        struct.pack_into('<f', b, p, struct.unpack_from('<f', d, p)[0] * f)          # length
        for i in range(n):
            o = p + 6 + i * 28
            x, y, z, dx, dy, dz, w = struct.unpack_from('<7f', d, o)
            struct.pack_into('<7f', b, o, _sp(x, f, pivot[0]), _sp(y, f, pivot[1]), _sp(z, f, pivot[2]), dx, dy, dz, w * f)
        mm = struct.unpack_from('<H', d, e)[0] if e + 2 <= len(d) else 0
        edges_ok = False
        if e not in keys and 0 < mm < 5000 and e + 2 + mm * 28 <= len(d):
            # not every spline has an edge list after its points: take it only when every
            # edge point is a real number lying along the spline
            pts = np.array([struct.unpack_from('<3f', d, p + 6 + i * 28) for i in range(n)])
            with np.errstate(all='ignore'):
                E = np.array([struct.unpack_from('<6f', d, e + 2 + i * 28) for i in range(mm)]) / 100.0
                lo, hi = pts.min(0) - 1000, pts.max(0) + 1000
                edges_ok = bool(np.isfinite(E).all() and (E[:, :3] >= lo).all() and (E[:, :3] <= hi).all()
                                and (E[:, 3:] >= lo).all() and (E[:, 3:] <= hi).all())
        if edges_ok:
            for i in range(mm):
                o = e + 2 + i * 28
                v = list(struct.unpack_from('<7f', d, o))
                for k in range(6):          # left/right edge points, centimetres
                    v[k] = _sp(v[k] / 100.0, f, pivot[k % 3]) * 100.0
                struct.pack_into('<7f', b, o, *v)
        n_spl += 1
    for p in reversed(dense):         # these change size: splice from the end
        body, e, _ = _resample_dense(d, p, f, pivot)
        b[p:e] = body
    return bytes(b), n_spl


# ---------------------------------------------------------------- water
def scale_water(d, f, pivot):
    """Every vkWaterGeom in d (a .WTR or an archive holding the copy)."""
    geoms = water.parse(d)
    out = bytearray(d)
    for g in reversed(geoms):           # from the end: earlier offsets stay valid
        W, H = g['W'], g['H']
        nW, nH = max(1, math.ceil(W * f)), max(1, math.ceil(H * f))
        jj = np.minimum((np.arange(nH) / f).astype(int), H - 1)
        ii = np.minimum((np.arange(nW) / f).astype(int), W - 1)
        mask = np.asarray(g['mask'])[jj][:, ii].astype(np.uint8)
        M = list(g['m'])
        M[12], M[13], M[14] = _sp(M[12], f, pivot[0]), _sp(M[13], f, pivot[1]), _sp(M[14], f, pivot[2])
        mo = g['mask_off']
        hdr = mo - 64 - 24                # u32 W, u32 H, f32 rgba[4], then the matrix
        new = struct.pack('<II', nW, nH) + struct.pack('<4f', *g['color']) + struct.pack('<16f', *M) + mask.tobytes()
        out[hdr:mo + W * H] = new
    return bytes(out), len(geoms)


# ---------------------------------------------------------------- props
def scale_props(dd, f, pivot):
    S = matrix(f, pivot)
    b = bytearray(dd)
    n = 0
    for name, ob in models.models_in(dd).items():
        if not name.lower().endswith('_ext.vk'):
            continue
        r = models.read_model(dd, ob)
        for ref in (r['refs'] if r else []):
            L = np.array(ref['local'], np.float64).reshape(4, 4)
            Wm = np.array(ref['m'], np.float64).reshape(4, 4)
            try:
                P = np.linalg.inv(L) @ Wm          # the ref's parent transform
                L2 = Wm @ S @ np.linalg.inv(P)
            except np.linalg.LinAlgError:
                L2 = L @ S
            struct.pack_into('<16f', b, ref['moff'], *L2.astype(np.float32).ravel().tolist())
            n += 1
    return bytes(b), n


# ---------------------------------------------------------------- geometry
def scale_world(pck, f, pivot):
    e = leveledit.LevelEdit(pck)
    nd = e.transform(list(range(len(e.ids))), matrix(f, pivot))
    nd, nw = scale_water(nd, f, pivot)
    return nd, len(e.ids), nw
