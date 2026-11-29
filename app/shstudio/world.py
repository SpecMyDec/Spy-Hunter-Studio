"""vkTrack: a level's world geometry inside XX.PCK / MPXX.PCK.

Layout of the vkTrack class data (all little-endian, packed, unaligned):
    spatial tree header ...
    u32 nmat, nmat x material:
        u16 ntex, ntex x (u16 len, name, '\\0', u16 ?), 8 bytes flags
    u32 ngroups (e.g. 399 in FR1)
    ngroups x:  u16 ?, u16 nmesh, nmesh x mesh, then a per-group tree/collision
                block (4-8 KB) before the next group's header
    mesh: u16 material, u32 nverts, u32 nstrips, u16 strip_len[nstrips],
          nverts x vertex (24 bytes: f32 x,y,z; u8 r,g,b,a (0x80 = 1.0); f32 u,v)
Each strip is a triangle strip over consecutive vertices.

Edits are made in place (positions, colours, UVs, material index), so the
archive never changes size. The tree/collision blocks are not rebuilt, so big
moves of geometry can leave invisible walls or culling where the old shape was.
"""
import base64
import re
import struct

import numpy as np

from . import vk

VDT = np.dtype([('p', '<f4', 3), ('c', 'u1', 4), ('uv', '<f4', 2)])


class Mesh:
    __slots__ = ('off', 'mat', 'lens', 'vert_off', 'nv')


class World:
    pass


def _materials(seg, o):
    n = struct.unpack_from('<I', seg, o)[0]
    o += 4
    mats = []
    for _ in range(n):
        nt = struct.unpack_from('<H', seg, o)[0]
        o += 2
        texs = []
        for _ in range(nt):
            ln = struct.unpack_from('<H', seg, o)[0]
            texs.append(seg[o + 2:o + 2 + ln].decode('latin1'))
            o += 2 + ln + 1 + 2
        flags = seg[o:o + 8].hex()
        o += 8
        mats.append({'textures': texs, 'flags': flags})
    return mats, o


def _scan(seg, start, nmat):
    out = []
    o, L = start, len(seg)
    unpack = struct.unpack_from
    while o < L - 12:
        mat, nv, ns = unpack('<HII', seg, o)
        if mat < nmat and 3 <= nv <= 8000 and 1 <= ns <= nv // 3 + 1 and o + 10 + 2 * ns <= L:
            lens = unpack(f'<{ns}H', seg, o + 10)
            if sum(lens) == nv and min(lens) >= 3:
                vo = o + 10 + 2 * ns
                if vo + nv * 24 <= L and seg[vo + 15] <= 0x80 and seg[vo + (nv - 1) * 24 + 15] <= 0x80:
                    x, y, z = unpack('<3f', seg, vo)
                    if abs(x) < 1e5 and abs(y) < 1e5 and abs(z) < 1e5:
                        m = Mesh()
                        m.off, m.mat, m.lens, m.vert_off, m.nv = o, mat, lens, vo, nv
                        out.append(m)
                        o = vo + nv * 24
                        continue
        o += 1
    return out


def parse(d):
    """Parse the vkTrack in level archive bytes d. Offsets are absolute in d."""
    tr = next((ob for ob in vk.objects(d) if ob.cls == 'vkTrack' and ob.data_off), None)
    if tr is None:
        raise ValueError('This archive has no level geometry (vkTrack)')
    seg = memoryview(d)[tr.data_off:tr.end].tobytes()
    m = re.search(rb'\x01\x00[\x02-\x50]\x00[\x20-\x7e]+?\.rgba?\x00', seg)
    if not m:
        raise ValueError('vkTrack material table not found')
    mats, end = _materials(seg, m.start() - 4)
    meshes = _scan(seg, end, len(mats))
    base = tr.data_off
    for me in meshes:
        me.off += base
        me.vert_off += base
    w = World()
    w.materials, w.meshes, w.obj = mats, meshes, tr
    return w


def mesh_vertices(d, me):
    return np.frombuffer(d, dtype=VDT, count=me.nv, offset=me.vert_off)


def strip_indices(lens, base=0):
    idx = []
    k = base
    for ln in lens:
        for i in range(ln - 2):
            if i & 1:
                idx += (k + i + 1, k + i, k + i + 2)
            else:
                idx += (k + i, k + i + 1, k + i + 2)
        k += ln
    return idx


def pack(d, w):
    """Geometry for the 3D viewer, merged per material.
    Returns {'materials': [...], 'groups': [{mat, pos, uv, col, idx (base64), meshes: [[mesh_i, vstart, nv]]}]}"""
    by_mat = {}
    for i, me in enumerate(w.meshes):
        by_mat.setdefault(me.mat, []).append(i)
    groups = []
    lo = np.array([1e9, 1e9, 1e9]); hi = -lo
    for mat, ids in sorted(by_mat.items()):
        verts = [mesh_vertices(d, w.meshes[i]) for i in ids]
        v = np.concatenate(verts)
        idx, ranges, k = [], [], 0
        for i, vv in zip(ids, verts):
            idx += strip_indices(w.meshes[i].lens, k)
            ranges.append([i, k, len(vv)])
            k += len(vv)
        pos = np.ascontiguousarray(v['p'], dtype='<f4')
        lo = np.minimum(lo, pos.min(axis=0)); hi = np.maximum(hi, pos.max(axis=0))
        col = np.minimum(v['c'].astype(np.uint16) * 2, 255).astype(np.uint8)
        groups.append({
            'mat': int(mat),
            'pos': base64.b64encode(pos.tobytes()).decode(),
            'uv': base64.b64encode(np.ascontiguousarray(v['uv'], dtype='<f4').tobytes()).decode(),
            'col': base64.b64encode(np.ascontiguousarray(col).tobytes()).decode(),
            'idx': base64.b64encode(np.array(idx, dtype='<u4').tobytes()).decode(),
            'meshes': ranges,
        })
    return {'materials': w.materials, 'groups': groups,
            'bounds': [lo.tolist(), hi.tolist()],
            'nverts': int(sum(m.nv for m in w.meshes)), 'nmeshes': len(w.meshes)}


# ------------------------------------------------------------------ edits (in place)

def set_mesh_material(d, w, mesh_i, mat):
    me = w.meshes[mesh_i]
    if not 0 <= mat < len(w.materials):
        raise ValueError('material index out of range')
    b = bytearray(d)
    struct.pack_into('<H', b, me.off, mat)
    me.mat = mat
    return bytes(b)


def set_mesh_positions(d, w, mesh_i, pos):
    """pos: (nv,3) float array, same vertex count and order."""
    me = w.meshes[mesh_i]
    pos = np.asarray(pos, dtype='<f4').reshape(-1, 3)
    if len(pos) != me.nv:
        raise ValueError(f'mesh {mesh_i} has {me.nv} vertices, got {len(pos)}')
    b = bytearray(d)
    arr = np.frombuffer(b, dtype=VDT, count=me.nv, offset=me.vert_off)
    arr = arr.copy()
    arr['p'] = pos
    b[me.vert_off:me.vert_off + me.nv * 24] = arr.tobytes()
    return bytes(b)


def translate_mesh(d, w, mesh_i, dx, dy, dz):
    v = mesh_vertices(d, w.meshes[mesh_i])['p'].astype(np.float64)
    return set_mesh_positions(d, w, mesh_i, v + [dx, dy, dz])


# ------------------------------------------------------------------ OBJ round trip

def to_obj(d, w, mtl_name='level.mtl', tex_names=None):
    """Wavefront OBJ with one object per mesh ('mesh_<i>'), vertices in file order,
    so the same file can be imported back (positions only)."""
    out = [f'# Spy Hunter Studio level export\nmtllib {mtl_name}\n']
    vbase = 1
    for i, me in enumerate(w.meshes):
        v = mesh_vertices(d, me)
        out.append(f'o mesh_{i}\nusemtl mat_{me.mat}\n')
        out.append(''.join(f'v {p[0]:.5f} {p[2]:.5f} {-p[1]:.5f} {c[0]/128:.4f} {c[1]/128:.4f} {c[2]/128:.4f}\n'
                           for p, c in zip(v['p'], v['c'])))
        out.append(''.join(f'vt {t[0]:.5f} {1 - t[1]:.5f}\n' for t in v['uv']))
        idx = strip_indices(me.lens, vbase)
        out.append(''.join(f'f {a}/{a} {b}/{b} {c}/{c}\n' for a, b, c in zip(idx[0::3], idx[1::3], idx[2::3])))
        vbase += me.nv
    mtl = []
    for k, m in enumerate(w.materials):
        mtl.append(f'newmtl mat_{k}\nKd 1 1 1\n')
        if m['textures'] and tex_names and m['textures'][0].lower() in tex_names:
            mtl.append(f'map_Kd {tex_names[m["textures"][0].lower()]}\n')
    return ''.join(out), ''.join(mtl)


def from_obj(d, w, text):
    """Apply vertex positions from an OBJ written by to_obj (and edited, e.g. in
    Blender, without adding/removing vertices). Returns (new bytes, report)."""
    objs, cur, verts = {}, None, []
    for line in text.splitlines():
        if line.startswith('o ') or line.startswith('g '):
            cur = line[2:].strip()
            objs.setdefault(cur, [])
        elif line.startswith('v '):
            p = line.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
            if cur is not None:
                objs[cur].append(len(verts) - 1)
    b = d
    changed, skipped = 0, []
    for name, vi in objs.items():
        m = re.match(r'mesh_(\d+)', name)
        if not m:
            continue
        i = int(m.group(1))
        if i >= len(w.meshes):
            skipped.append(f'{name}: no such mesh')
            continue
        if len(vi) != w.meshes[i].nv:
            skipped.append(f'{name}: {len(vi)} vertices, expected {w.meshes[i].nv}')
            continue
        P = np.array([verts[k] for k in vi], dtype=np.float64)
        game = np.stack([P[:, 0], -P[:, 2], P[:, 1]], axis=1)
        old = mesh_vertices(b, w.meshes[i])['p']
        if np.abs(old - game).max() > 1e-3:
            b = set_mesh_positions(b, w, i, game)
            changed += 1
    return b, changed, skipped
