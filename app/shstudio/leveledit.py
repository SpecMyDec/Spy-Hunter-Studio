"""In-app editing of a level's world geometry (vkTrack inside XX.PCK).

A LevelEdit holds the archive split into objects plus the parsed Track.
Every operation edits the Track, rebuilds the collision tree of each touched
group (and the top tree), writes the archive, and keeps an undo copy.

Mesh ids are the flat order of Track.all_meshes() (group by group).
"""
import struct

import numpy as np

from . import models, texture, trackfile as TF, vkstream

SURFACES = {   # first flag word of a material = how it collides / sounds
    0: 'Default', 2: 'Concrete / asphalt', 3: 'Brick / cobbles', 4: 'Metal', 5: 'Gravel / dirt road',
    6: 'Grass', 7: 'Wood', 8: 'Cliff / gravel', 9: 'Rails / steps', 11: 'Plaster (buildings)',
    12: 'River edge / marsh', 13: 'Road blend', 14: 'Stone street', 15: 'Hull / ramp', 16: 'Metal walkway',
    17: 'Tunnel', -1: 'No collision (drive through)', -2: 'Invisible wall',
}
MAX_UNDO = 15


def _flag_surface(flags_hex):
    v = struct.unpack('<i', bytes.fromhex(flags_hex)[:4])[0]
    return v


def _tkey(name):
    return name.replace(chr(92), '/').split('/')[-1].lower()


GROUP_TRIS = 500      # the most triangles any shipped group has
GROUP_VERTS = 1000


def _tagged(new, old):
    new.tag = getattr(old, 'tag', False)
    return new


def _split_groups(meshes):
    """Pack meshes into new groups of at most GROUP_TRIS triangles / GROUP_VERTS
    vertices, like the game's own groups (a big mesh is cut between strips)."""
    pieces = []
    for m in meshes:
        lens, start, cur, ntri = [], 0, 0, 0
        k = 0
        for ln in m.lens:
            if lens and (ntri + ln - 2 > GROUP_TRIS or cur + ln > GROUP_VERTS):
                pieces.append(_tagged(TF.Mesh(m.mat, lens, m.v[start:start + cur].copy(), m.collide), m))
                start, lens, cur, ntri = k, [], 0, 0
            lens.append(ln)
            cur += ln
            ntri += ln - 2
            k += ln
        if lens:
            pieces.append(_tagged(TF.Mesh(m.mat, lens, m.v[start:start + cur].copy(), m.collide), m))
    groups, g, gt = [], None, 0
    for m in pieces:
        if g is None or gt + m.ntri > GROUP_TRIS or g.nverts + len(m.v) > GROUP_VERTS:
            g, gt = TF.Group(), 0
            groups.append(g)
        g.meshes.append(m)
        gt += m.ntri
    return groups


def _walk(groups):
    """First violation of the material order, or None. The game needs: walking groups
    and meshes in file order, each material's first use has a higher number than
    every material used before it (unused materials are fine)."""
    seen, hi = set(), -1
    for gi, g in enumerate(groups):
        for mi, m in enumerate(g.meshes):
            if m.mat in seen:
                continue
            if m.mat < hi:
                return gi, mi, hi
            seen.add(m.mat)
            hi = m.mat
    return None


def _count_violations(groups, limit=50):
    """how many first uses are out of order (capped)"""
    seen, hi, n = set(), -1, 0
    for g in groups:
        for m in g.meshes:
            if m.mat in seen:
                continue
            seen.add(m.mat)
            if m.mat < hi:
                n += 1
                if n >= limit:
                    return n
            else:
                hi = m.mat
    return n


def normalize(pieces, track):
    """Keep the archive in the form the game needs (worked out in PCSX2, 2026-11-28;
    every shipped level follows it, breaking it makes the game draw no world):

    1. existing materials are never renumbered (doing so loses the world even when
       the order below holds); new ones are only appended;
    2. walking groups/meshes in file order, every material's first use has a higher
       number than the materials used before it;
    3. every texture a material uses is stored before the vkTrack. Existing ones
       keep their place; newly needed ones are added at the end of that run.

    Meshes that break rule 2 are moved into new groups at the end of the track
    (with a copy of their material when that is needed). Returns the vkTrack index.
    """
    groups = track.groups
    for _ in range(2000):
        v = _walk(groups)
        if v is None:
            break
        gi, mi, hi = v
        a = groups[gi].meshes[mi].mat
        # option X: the earlier meshes that used the high material too early
        X = [(g, k) for g in range(gi + 1) for k, m in enumerate(groups[g].meshes)
             if m.mat == hi and (g < gi or k < mi)]
        # option Y: every mesh of the out-of-order material
        Y = [(g, k) for g in range(len(groups)) for k, m in enumerate(groups[g].meshes) if m.mat == a]
        best = None
        for opt in (X, Y):
            trial = [TF.Group() for _ in groups]
            moved = set(opt)
            for g, grp in enumerate(groups):
                trial[g].meshes = [m for k, m in enumerate(grp.meshes) if (g, k) not in moved]
            trial.append(TF.Group())
            trial[-1].meshes = [groups[g].meshes[k] for g, k in opt]
            score = _count_violations(trial)
            if best is None or score < best[0]:
                best = (score, opt)
        opt = best[1]
        moved = set(opt)
        out = [groups[g].meshes[k] for g, k in sorted(opt)]
        for g in sorted({g for g, _ in opt}):
            groups[g].meshes = [m for k, m in enumerate(groups[g].meshes) if (g, k) not in moved]
            track.mark(g)
        # at the end, a material not used anywhere earlier must outrank everything used before
        used_before = {m.mat for g in groups for m in g.meshes}
        top = max(used_before) if used_before else -1
        clone = {}
        for m in sorted(out, key=lambda m: m.mat):
            if m.mat not in used_before and m.mat < top:
                if m.mat not in clone:
                    raw = track.mat_raw[m.mat]
                    track.mat_raw.append(raw)
                    track.mat_info.append(dict(track.mat_info[m.mat]))
                    clone[m.mat] = len(track.mat_raw) - 1
                m.mat = clone[m.mat]
        out.sort(key=lambda m: m.mat)
        for g in _split_groups(out):
            groups.append(g)
            track.mark(len(groups) - 1)
    # groups emptied by the moves are dropped (nothing refers to group numbers but the top tree)
    if any(not g.meshes for g in groups):
        groups[:] = [g for g in groups if g.meshes]
        track.top_dirty = True
    # textures
    ti = next(i for i, p in enumerate(pieces) if p.cls == 'vkTrack')
    pre_keys = {_tkey(p.name) for p in pieces[:ti] if p.cls == 'vkDMATexture'}
    tex = {}
    for p in pieces:
        if p.cls == 'vkDMATexture':
            tex.setdefault(_tkey(p.name), p)
    add = []
    for info in track.mat_info:
        for x in info['textures']:
            k = _tkey(x)
            if k not in pre_keys and k not in add:
                add.append(k)
    missing = [k for k in add if k not in tex]
    if missing:
        raise ValueError('The level uses textures it does not contain: ' + ', '.join(missing[:5]))
    if add:
        moving = [tex[k] for k in add]
        ids = {id(p) for p in moving}
        rest = [p for p in pieces[ti + 1:] if id(p) not in ids]
        pieces[:] = pieces[:ti] + moving + [pieces[ti]] + rest
        ti += len(moving)
    return ti


def normalize_archive(data):
    """normalize() on archive bytes; returns bytes (unchanged if already in order or no track)."""
    pieces, tail = vkstream.split(data)
    if not any(p.cls == 'vkTrack' for p in pieces):
        return data
    ti = next(i for i, p in enumerate(pieces) if p.cls == 'vkTrack')
    p = pieces[ti]
    t = TF.Track.parse(p.body[p.data_off:])
    names_before = [q.name for q in pieces]
    ti = normalize(pieces, t)
    if not t.top_dirty and [q.name for q in pieces] == names_before:
        return data
    p = pieces[ti]
    p.body = p.body[:p.data_off] + t.serialize()
    return vkstream.join(pieces, tail)


SUN_SCALE = 88          # vertex colour of a face lit by ambient + diffuse 1.0 (128 = the texture as it is)


def sun_colours(normals, sun, scale=SUN_SCALE):
    """Vertex colours (n x 3 bytes) for unit normals lit by the level's sun (levelmods.sun_get:
    direction points from the sun down to the ground, so a face is lit by -N.direction;
    the shipped levels' baked colours follow the same sign): ambient + diffuse x lit."""
    N = np.asarray(normals, np.float64)
    L = np.asarray(sun.get('direction') or (0, 0, -1), np.float64)
    L = L / (np.linalg.norm(L) or 1.0)
    lit = np.clip(-(N @ L), 0.0, 1.0)[:, None]
    f = np.asarray(sun.get('ambient') or (0.5, 0.5, 0.5), np.float64)[None, :] + \
        np.asarray(sun.get('diffuse') or (0.8, 0.8, 0.8), np.float64)[None, :] * lit
    return np.clip(np.round(f * scale), 0, 255).astype(np.uint8)


def vertex_normals(P, lens):
    """Smooth normals of a strip mesh (faces in the strips' alternating order, area-weighted)."""
    from . import world
    P = np.asarray(P, np.float64)
    N = np.zeros_like(P)
    idx = np.array(world.strip_indices(lens), np.int64).reshape(-1, 3)
    if len(idx):
        fn = np.cross(P[idx[:, 1]] - P[idx[:, 0]], P[idx[:, 2]] - P[idx[:, 0]])
        for k in range(3):
            np.add.at(N, idx[:, k], fn)
    n = np.linalg.norm(N, axis=1, keepdims=True)
    N = np.where(n > 1e-12, N / np.maximum(n, 1e-12), np.array([0.0, 0.0, 1.0]))
    return N


class LevelEdit:
    def __init__(self, data):
        self.undo, self.redo = [], []
        self.load(data)

    # ------------------------------------------------------------ state
    def load(self, data):
        self.data = data
        self.pieces, self.tail_path = vkstream.split(data)
        self.ti = next(i for i, p in enumerate(self.pieces) if p.cls == 'vkTrack')
        p = self.pieces[self.ti]
        self.track = TF.Track.parse(p.body[p.data_off:])
        self._pending = []
        self.last_ids = []
        self._index()

    def _index(self):
        self.ids = [(gi, mi) for gi, mi, _ in self.track.all_meshes()]

    def mesh(self, i):
        gi, mi = self.ids[i]
        return self.track.groups[gi].meshes[mi]

    def _commit(self):
        if self._pending:
            new = sorted(self._pending, key=lambda m: m.mat)
            self._pending = []
            for g in _split_groups(new):
                self.track.groups.append(g)
                self.track.mark(len(self.track.groups) - 1)
        self.ti = normalize(self.pieces, self.track)
        # ids of the meshes this edit targeted, after any moves (so the UI keeps its selection)
        self.last_ids = [k for k, (_, _, m) in enumerate(self.track.all_meshes()) if getattr(m, 'tag', False)]
        p = self.pieces[self.ti]
        p.body = p.body[:p.data_off] + self.track.serialize()
        self.undo.append(self.data)
        del self.undo[:-MAX_UNDO]
        self.redo.clear()
        self.data = vkstream.join(self.pieces, self.tail_path)
        # groups are clean again (their trees are now in the bytes)
        self.load_keep_undo(self.data, self.last_ids)
        return self.data

    def load_keep_undo(self, data, ids=()):
        u, r = self.undo, self.redo
        self.load(data)
        self.undo, self.redo = u, r
        self.last_ids = list(ids)

    def do_undo(self):
        if not self.undo:
            raise ValueError('Nothing to undo')
        self.redo.append(self.data)
        self.load_keep_undo(self.undo.pop())
        return self.data

    def do_redo(self):
        if not self.redo:
            raise ValueError('Nothing to redo')
        self.undo.append(self.data)
        self.load_keep_undo(self.redo.pop())
        return self.data

    # ------------------------------------------------------------ info
    def materials(self):
        out = []
        for i, info in enumerate(self.track.mat_info):
            out.append({'i': i, 'textures': info['textures'], 'surface': _flag_surface(info['flags'])})
        return out

    # ------------------------------------------------------------ edits
    def transform(self, ids, M):
        """M: 4x4 row-vector matrix (p' = [p,1] @ M), applied to positions."""
        M = np.asarray(M, np.float64).reshape(4, 4)
        for i in ids:
            gi, mi = self.ids[i]
            m = self.track.groups[gi].meshes[mi]
            P = np.c_[m.v['p'].astype(np.float64), np.ones(len(m.v))] @ M
            m.v['p'] = P[:, :3]
            m.tag = True
            self.track.mark(gi)
        return self._commit()

    def sun_light(self, sun, ids=None):
        """The scenery's vertex colours from the level's sun (the game draws the level with
        its vertex colours; only models are lit by the sun as they move): every mesh, or
        those of ids. Its alpha is kept."""
        for i in (range(len(self.ids)) if ids is None else ids):
            m = self.mesh(i)
            if not len(m.v):
                continue
            m.v['c'][:, :3] = sun_colours(vertex_normals(m.v['p'], m.lens), sun)
        return self._commit()

    def rebuild_collision(self):
        """Rebuild every group's collision tree and the top tree from the current geometry."""
        for gi in range(len(self.track.groups)):
            self.track.mark(gi)
        return self._commit()

    def delete(self, ids):
        by_group = {}
        for i in ids:
            gi, mi = self.ids[i]
            by_group.setdefault(gi, []).append(mi)
        for gi, mis in by_group.items():
            g = self.track.groups[gi]
            keep = [m for k, m in enumerate(g.meshes) if k not in set(mis)]
            if not keep:
                # a group must keep something: leave one tiny degenerate-free triangle far below
                lo, hi = g.bbox()
                v = np.zeros(3, TF.VDT)
                v['p'] = [lo, lo + [0.01, 0, 0], lo + [0, 0.01, 0]]
                v['p'][:, 2] -= 2000
                v['c'] = 0x80
                keep = [TF.Mesh(g.meshes[0].mat, [3], v, collide=False)]
            g.meshes = keep
            self.track.mark(gi)
        return self._commit()

    def duplicate(self, ids, offset=(0, 0, 0)):
        for i in ids:
            gi, mi = self.ids[i]
            m = self.track.groups[gi].meshes[mi].copy()
            m.v['p'] = m.v['p'] + np.asarray(offset, np.float32)
            self._add_mesh(m)
        return self._commit()

    def set_material(self, ids, mat):
        if not 0 <= mat < len(self.track.mat_raw):
            raise ValueError('material index out of range')
        for i in ids:
            gi, mi = self.ids[i]
            self.track.groups[gi].meshes[mi].mat = mat
            self.track.groups[gi].meshes[mi].tag = True
            self.track.mark(gi)
        return self._commit()

    def set_collision(self, ids, surface):
        """surface: int as in SURFACES. Each used material gets a copy with that
        surface word (the original stays for other surfaces)."""
        surface = int(surface)
        made = {}
        for i in ids:
            gi, mi = self.ids[i]
            m = self.track.groups[gi].meshes[mi]
            if m.mat not in made:
                raw = bytearray(self.track.mat_raw[m.mat])
                raw[-8:-4] = struct.pack('<i', surface)
                info = dict(self.track.mat_info[m.mat])
                info['flags'] = bytes(raw[-8:]).hex()
                made[m.mat] = self.track.add_material(bytes(raw), info)
            m.mat = made[m.mat]
            m.tag = True
            m.collide = True        # -1 = drive through by the surface word; the triangles stay in the tree
            self.track.mark(gi)
        return self._commit()

    # ------------------------------------------------------------ adding geometry
    def _add_mesh(self, m):
        """New geometry goes into new groups at the end of the track (packed by
        _split_groups when the edit is committed), so its materials can only come
        after every existing one, as the game requires (see normalize)."""
        self._pending.append(m)

    def _material_for_texture(self, tex_name, surface=0, src_data=None):
        key = tex_name.replace(chr(92), '/').split('/')[-1]
        for i, info in enumerate(self.track.mat_info):
            if info['textures'] and info['textures'][0].replace(chr(92), '/').split('/')[-1].lower() == key.lower() \
                    and _flag_surface(info['flags']) == surface:
                return i
        if src_data is not None and key.lower() not in vkstream.texture_names(self.pieces):
            vkstream.copy_texture(self.pieces, src_data, key)
            self.ti = next(i for i, p in enumerate(self.pieces) if p.cls == 'vkTrack')
        raw, info = TF.Track.make_material(key, struct.pack('<i', surface) + b'\0' * 4)
        return self.track.add_material(raw, info)

    def _need_invisible(self, ref_archives):
        key = 'invisible_walls.rgba'
        if key in vkstream.texture_names(self.pieces):
            return None
        for d in ref_archives:
            if key in vkstream.texture_names(vkstream.split(d)[0]):
                return d
        raise ValueError('No level has the invisible wall texture to copy')

    def add_shape(self, kind, M, size, surface=-2, ref_archives=(), material=None):
        """Collision shape: kind block | ramp | plate; size (x, y, z) in local units
        centred on the origin (ramp rises along +y); M places it in the world."""
        sx, sy, sz = (float(s) / 2 for s in size)
        if kind == 'plate':
            sz = 0.05
        P = np.array([[-sx, -sy, -sz], [sx, -sy, -sz], [sx, sy, -sz], [-sx, sy, -sz],
                      [-sx, -sy, sz], [sx, -sy, sz], [sx, sy, sz], [-sx, sy, sz]], np.float64)
        if kind == 'ramp':
            P[4, 2] = P[5, 2] = -sz          # front top edge down to the floor
        faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        P = np.c_[P, np.ones(8)] @ np.asarray(M, np.float64).reshape(4, 4)
        verts, lens = [], []
        for a, b, c, d in faces:
            for idx in (a, b, d, c):      # strip order for a quad
                verts.append(P[idx, :3])
            lens.append(4)
        v = np.zeros(len(verts), TF.VDT)
        v['p'] = np.array(verts)
        v['c'] = 0x80
        v['uv'] = np.tile([[0, 0], [1, 0], [0, 1], [1, 1]], (len(faces), 1))
        if material is None:
            src = self._need_invisible(ref_archives)
            mat = self._material_for_texture('invisible_walls.rgba', surface, src)
        else:
            mat = int(material)
        self._add_mesh(TF.Mesh(mat, lens, v, collide=True))
        return self._commit()

    def paste(self, src_data, src_ids, M=None):
        """Copy meshes (by flat id) from another level archive into this one,
        bringing materials and textures along."""
        src = LevelEdit(src_data)
        Mm = None if M is None else np.asarray(M, np.float64).reshape(4, 4)
        mat_map = {}
        for i in src_ids:
            m = src.mesh(i).copy()
            if m.mat not in mat_map:
                info = src.track.mat_info[m.mat]
                raw = src.track.mat_raw[m.mat]
                for t in info['textures']:
                    k = t.replace(chr(92), '/').split('/')[-1].lower()
                    if k not in vkstream.texture_names(self.pieces):
                        vkstream.copy_texture(self.pieces, src_data, k)
                self.ti = next(j for j, p in enumerate(self.pieces) if p.cls == 'vkTrack')
                mat_map[m.mat] = self.track.add_material(raw, dict(info))
            m.mat = mat_map[m.mat]
            if Mm is not None:
                m.v['p'] = (np.c_[m.v['p'].astype(np.float64), np.ones(len(m.v))] @ Mm)[:, :3]
            self._add_mesh(m)
        return self._commit()

    def place_model(self, model_data, model_name, tex_data, M, surface=0, collide=True):
        """Bake a vkModel (from any level's XXD.PCK, textures from that level's
        XX.PCK) into this level's world geometry at matrix M."""
        ms = models.models_in(model_data)
        if model_name not in ms:
            raise KeyError(model_name)
        r = models.read_model(model_data, ms[model_name])
        Mw = np.asarray(M, np.float64).reshape(4, 4)
        added = 0
        for part in r['parts']:
            P = np.c_[part['v']['p'].astype(np.float64), np.ones(len(part['v']))] @ np.asarray(part['m']) @ Mw
            v = np.zeros(len(P), TF.VDT)
            v['p'] = P[:, :3]
            # simple top light from the normals so baked props are not flat
            # normals from the triangles (the stored s8 normals are not plain vectors)
            n = np.zeros((len(P), 3))
            tri = np.array(models.strip_tris(part['lens']), np.int64).reshape(-1, 3)
            if len(tri):
                fn = np.cross(P[tri[:, 1], :3] - P[tri[:, 0], :3], P[tri[:, 2], :3] - P[tri[:, 0], :3])
                for k in range(3):
                    np.add.at(n, tri[:, k], fn)
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            n[:, 2] = np.abs(n[:, 2])        # two-sided: shade by steepness, not facing
            shade = np.clip(0.55 + 0.45 * n[:, 2], 0.35, 1.0)
            v['c'][:, :3] = (shade[:, None] * 0x80).astype(np.uint8)
            v['c'][:, 3] = 0x80
            v['uv'] = part['v']['uv']
            tex = part['tex'] or ''
            key = tex.replace(chr(92), '/').split('/')[-1]
            if key and key.lower() in {k for k in vkstream.texture_names(vkstream.split(tex_data)[0])}:
                mat = self._material_for_texture(key, surface, tex_data)
            elif key and key.lower() in vkstream.texture_names(self.pieces):
                mat = self._material_for_texture(key, surface)
            else:
                mat = 0
            self._add_mesh(TF.Mesh(mat, part['lens'], v, collide=collide))
            added += 1
        if not added:
            raise ValueError(f'{model_name} has no geometry to place')
        return self._commit()
