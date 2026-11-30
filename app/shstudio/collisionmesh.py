"""A level's collision as an editable mesh (.obj).

The game has no separate collision mesh: the drawn triangles are the collision (each in
the collision trees, its material's surface word saying how it feels: road, grass, ...;
-1 = drive through, -2 = invisible wall). So:

* export: every triangle, one OBJ material per surface type, named "surf<N>_<name>"
  (drive-through ones too, as "surf-1_drive_through", for reference). Blender-style Y-up.
* import: the mesh is added as invisible triangles (the invisible_walls texture, like the
  game's own invisible walls and ramps), each OBJ material giving the surface: a
  "surf<N>" prefix, else guessed from the name (grass, dirt, metal, ...). Materials named
  drive_through / surf-1 are skipped. With replace=True the level's own triangles leave the
  collision trees first (each group keeps one 1 mm triangle: an empty tree crashes the
  game), so only the imported mesh is solid. Marking them drive-through (-1) instead does
  not work: the ground test only uses the nearest triangle under the car.
"""
import math
import re
import struct

import numpy as np

from . import leveledit, objlevel, trackfile as TF

CELL = 128.0
INVISIBLE = 'invisible_walls.rgba'


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')


def surface_names():
    return {k: _slug(v) for k, v in leveledit.SURFACES.items()}


def export(level_pck):
    """-> (obj text, mtl text, {surface: triangle count})"""
    e = leveledit.LevelEdit(level_pck)
    names = surface_names()
    by_surf = {}
    for g in e.track.groups:
        for m in g.meshes:
            if not m.collide or _keeper(m):
                continue
            surf = leveledit._flag_surface(e.track.mat_info[m.mat]['flags'])
            p = m.v['p'].astype(np.float64)
            k = 0
            for n in m.lens:
                for t in range(n - 2):
                    tri = p[k + t:k + t + 3]
                    if t % 2:                      # strip winding alternates
                        tri = tri[[1, 0, 2]]
                    by_surf.setdefault(surf, []).append(tri)
                k += n
    out = ['# collision mesh exported by Spy Hunter Studio (Y up)\n', 'mtllib collision.mtl\n', 'o collision\n']
    mtl = []
    vi = 1
    counts = {}
    for surf in sorted(by_surf):
        name = f'surf{surf}_{names.get(surf, "surface")}'
        mtl.append(f'newmtl {name}\nKd {0.3 + 0.07 * (surf % 9):.2f} 0.5 {0.9 - 0.06 * (surf % 9):.2f}\n')
        tris = by_surf[surf]
        counts[surf] = len(tris)
        out.append(f'usemtl {name}\n')
        out.append(''.join(f'v {x:.4f} {z:.4f} {-y:.4f}\n' for tri in tris for x, y, z in tri))
        out.append(''.join(f'f {vi + 3 * i} {vi + 3 * i + 1} {vi + 3 * i + 2}\n' for i in range(len(tris))))
        vi += 3 * len(tris)
    return ''.join(out), ''.join(mtl), counts


def has_collision(level_pck):
    """Whether any of the level's triangles is solid (a surface other than drive-through)."""
    e = leveledit.LevelEdit(level_pck)
    return any(m.collide and not _keeper(m) and leveledit._flag_surface(e.track.mat_info[m.mat]['flags']) != -1
               for g in e.track.groups for m in g.meshes)


def _keeper(m):
    """The 1 mm triangle a group keeps when its own triangles left the collision."""
    return len(m.v) == 3 and float(np.ptp(m.v['p'], axis=0).max()) < 0.01


def surface_of(material):
    mat = (material or '').lower()
    m = re.match(r'surf(-?\d+)', mat)
    if m:
        return int(m.group(1))
    if re.search(r'drive.?through|nocol', mat):
        return -1
    return objlevel.guess_surface(mat)


MATCH_CELL, MATCH_TOL = 0.05, 0.02           # triangle matching: centre buckets, corner tolerance


class _Index:
    """The level's triangles, found again by surface and corners within MATCH_TOL (an
    export re-saved by Blender comes back with float32 rounding)."""
    def __init__(self):
        self.cells = {}

    @staticmethod
    def _cell(c):
        return tuple(int(math.floor(x / MATCH_CELL)) for x in c)

    def add(self, surf, tri, item):
        tri = np.asarray(tri, np.float64)
        self.cells.setdefault(self._cell(tri.mean(0)), []).append([surf, tri, item, False])

    def take(self, surf, tri):
        """The best unused matching item (visible ones first), marked used; or None."""
        tri = np.asarray(tri, np.float64)
        cx, cy, cz = self._cell(tri.mean(0))
        best = None
        for dx in (0, -1, 1):
            for dy in (0, -1, 1):
                for dz in (0, -1, 1):
                    for rec in self.cells.get((cx + dx, cy + dy, cz + dz), ()):
                        if rec[3] or rec[0] != surf:
                            continue
                        d = np.abs(tri[:, None, :] - rec[1][None, :, :]).max(axis=2)
                        if d.min(axis=1).max() <= MATCH_TOL and d.min(axis=0).max() <= MATCH_TOL:
                            if best is None or (best[2][0] and not rec[2][0]):
                                best = rec
                            if not rec[2][0]:
                                break
        if best is None:
            return None
        best[3] = True
        return best[2]


def import_mesh(level_pck, obj_text, ref_archives=(), up='y', replace=True, scale=1.0):
    """The level with the mesh as collision. -> (bytes, report)

    replace=True: the mesh becomes the level's whole collision. Triangles of the level the
    mesh still has (same corners and surface: an edited export) simply stay solid; the
    level's triangles the mesh lacks leave the collision trees (Mesh.skip; a group left
    with none keeps one 1 mm triangle - an empty tree crashes the game); only new or
    changed triangles are added, as invisible collision. So re-importing an export after a
    few edits costs only the edits. replace=False: every triangle is added."""
    P, _UV, faces, _lib = objlevel.parse_obj(obj_text)
    if not len(P) or not faces:
        raise ValueError('The .obj file has no faces')
    if up == 'y':
        P = np.c_[P[:, 0], -P[:, 2], P[:, 1]]
    P = P * float(scale)
    e = leveledit.LevelEdit(level_pck)
    report = {'triangles': 0, 'skipped': 0, 'replaced': replace, 'surfaces': {}, 'kept': 0, 'removed': 0, 'deleted': 0}
    # the mesh's triangles by surface
    tris_in = []
    for mat, corners in faces:
        surf = surface_of(mat)
        if surf == -1:
            report['skipped'] += len(corners) - 2
            continue
        for k in range(1, len(corners) - 1):
            tris_in.append((surf, P[[corners[0][0], corners[k][0], corners[k + 1][0]]]))
    if replace:
        # candidates: every triangle of the level, by key; the level's own (visible)
        # triangles first, then invisible collision (an earlier import, invisible walls)
        def is_invisible(m):
            t = e.track.mat_info[m.mat]['textures']
            return bool(t) and 'invisible' in t[0].lower()
        index = _Index()
        for g in e.track.groups:
            for m in g.meshes:
                if _keeper(m):
                    continue
                surf = leveledit._flag_surface(e.track.mat_info[m.mat]['flags'])
                inv = is_invisible(m)
                p = m.v['p'].astype(np.float64)
                k = 0
                for n in m.lens:
                    for t in range(n - 2):
                        index.add(surf, p[k + t:k + t + 3], (inv, m, k + t))
                    k += n
        kept, new = set(), []
        for surf, tri in tris_in:
            hit = index.take(surf, tri)
            if hit:
                kept.add((id(hit[1]), hit[2]))
            else:
                new.append((surf, tri))
        report['kept'] = len(kept)
        removed = deleted = 0
        for gi in range(len(e.track.groups) - 1, -1, -1):
            g = e.track.groups[gi]
            changed = False
            keep_meshes = []
            for m in g.meshes:
                if _keeper(m):
                    changed = True                   # re-made below if still needed
                    continue
                starts, k = [], 0
                for n in m.lens:
                    starts += [k + i for i in range(n - 2)]
                    k += n
                mine = {t for t in starts if (id(m), t) in kept}
                if is_invisible(m) and all(n == 3 for n in m.lens) and len(mine) < len(starts):
                    # an earlier import: drop the triangles the mesh no longer has
                    idx = [i for i, t in enumerate(starts) if t in mine]
                    deleted += len(starts) - len(idx)
                    changed = True
                    if not idx:
                        continue
                    v = np.concatenate([m.v[3 * i:3 * i + 3] for i in idx])
                    m = TF.Mesh(m.mat, [3] * len(idx), v, collide=True)
                    keep_meshes.append(m)
                    continue
                skip = set(starts) - mine
                if m.collide != bool(mine) or (mine and skip != m.skip):
                    removed += len((set(starts) - m.skip) - mine) if m.collide else 0
                    m.collide = bool(mine)
                    m.skip = skip if mine else set()
                    changed = True
                keep_meshes.append(m)
            if not changed:
                continue
            e.track.mark(gi) if keep_meshes else None
            if not keep_meshes:
                del e.track.groups[gi]
                e.track.top_dirty = True
                continue
            g.meshes = keep_meshes
            if not any(mm.collide for mm in g.meshes):  # an empty tree crashes the game
                lo = np.min([mm.v['p'].min(0) for mm in g.meshes], axis=0).astype(np.float64)
                v = np.zeros(3, TF.VDT)
                v['p'] = [lo, lo + (0.001, 0, 0), lo + (0, 0.001, 0)]
                v['c'] = 0x80
                g.meshes.append(TF.Mesh(g.meshes[0].mat, [3], v, collide=True))
            e.track.mark(gi)
        report['removed'] = removed
        report['deleted'] = deleted
        tris_in = new
    src = e._need_invisible(ref_archives)
    mats = {}
    cells = {}
    for surf, tri in tris_in:
        c = tri.mean(0)
        key = (int(math.floor(c[0] / CELL)), int(math.floor(c[1] / CELL)))
        cells.setdefault(key, {}).setdefault(surf, []).append(tri)
    for surf in sorted({s for cm in cells.values() for s in cm}):
        mats[surf] = e._material_for_texture(INVISIBLE, surf, src)
        src = None                                 # copied once
    order = sorted(cells, key=lambda k: (k[1], k[0] if k[1] % 2 == 0 else -k[0]))
    for key in order:
        meshes = []
        for surf in sorted(cells[key], key=lambda s: mats[s]):
            tris = np.array(cells[key][surf], np.float64).reshape(-1, 3)
            v = np.zeros(len(tris), TF.VDT)
            v['p'] = tris
            v['c'] = 0x80
            meshes.append(TF.Mesh(mats[surf], [3] * (len(tris) // 3), v, collide=True))
            report['triangles'] += len(tris) // 3
            report['surfaces'][surf] = report['surfaces'].get(surf, 0) + len(tris) // 3
        for g in leveledit._split_groups(meshes):
            e.track.groups.append(g)
            e.track.mark(len(e.track.groups) - 1)
    return e._commit(), report
