"""A level built from a Wavefront .obj model (with its .mtl and textures).

The game has a fixed set of missions, so a "new level" takes over one level slot: its
road and scenery (the vkTrack in XX.PCK) are replaced by the model.

* geometry: polygons are fanned into triangles; each triangle is a 3-vertex strip; the
  triangles are bucketed into CELL x CELL grid cells so every group covers a compact
  area like the shipped levels, and cut into groups of at most 500 triangles / 1000
  vertices (leveledit._split_groups, the shipped limits)
* materials: one per .mtl material (its map_Kd texture), appended after the level's own
  materials (existing ones are never renumbered), numbered in order of first use while
  walking the cells, so the game's material-order rule holds without moving anything
* textures: each image becomes a new 256-colour vkDMATexture (cloned from one of the
  level's own as a template, renamed, re-encoded; at most 256 x 256)
* collision: "auto" = every face collides, the surface type guessed from the material /
  texture name (grass, dirt, metal, wood, rock, ...; road otherwise); materials named
  *nocol* / *invisible* (or everything, without auto collision) get surface -1 = drive
  through. Their triangles still go in the collision trees like the shipped levels'
  drive-through materials: a group with no collision triangles at all crashes the game
  (vkDMAGeom::intersect reads its empty tree).
* vertex colours: the level's sun on the faces (ambient + diffuse where they face it), or
  without a sun a soft light from the face normals, like baked props
* coordinates: OBJ files from Blender are Y-up by default (up='y'); the Studio's own OBJ
  export is Z-up (up='z')
"""
import math
import os
import re
import struct

import numpy as np

from . import leveledit, models, texture, trackfile as TF, vk, vkstream, water

CELL = 64.0
MAX_TEX = 256
SURFACE_WORDS = [            # (words in the material / texture name, surface)
    (('grass', 'lawn', 'turf', 'field', 'leaf', 'bush', 'hedge'), 6),
    (('dirt', 'sand', 'gravel', 'mud', 'soil', 'earth', 'dust'), 5),
    (('rock', 'cliff', 'stone', 'boulder', 'mountain'), 8),
    (('metal', 'steel', 'iron', 'grate', 'pipe'), 4),
    (('wood', 'plank', 'timber', 'board', 'crate'), 7),
    (('brick', 'cobble', 'pav'), 3),
    (('water', 'river', 'marsh', 'swamp'), 12),
    (('building', 'wall', 'plaster', 'house', 'concrete_wall'), 11),
]


def guess_surface(name):
    n = (name or '').lower()
    for words, surf in SURFACE_WORDS:
        if any(w in n for w in words):
            return surf
    return 2                     # concrete / asphalt


def parse_obj(text):
    """-> (positions [N,3], uvs [M,2], faces [(material, [(vi, ti or -1), ...])], mtllib)"""
    pos, uv, faces = [], [], []
    mat, mtllib = None, None
    for line in text.splitlines():
        if not line or line[0] == '#':
            continue
        parts = line.split()
        if not parts:
            continue
        tag = parts[0]
        if tag == 'v' and len(parts) >= 4:
            pos.append([float(parts[1]), float(parts[2]), float(parts[3])])
        elif tag == 'vt' and len(parts) >= 3:
            uv.append([float(parts[1]), float(parts[2])])
        elif tag == 'f' and len(parts) >= 4:
            corners = []
            for c in parts[1:]:
                bits = c.split('/')
                vi = int(bits[0])
                ti = int(bits[1]) if len(bits) > 1 and bits[1] else 0
                vi = vi - 1 if vi > 0 else len(pos) + vi
                ti = (ti - 1 if ti > 0 else len(uv) + ti) if ti else -1
                corners.append((vi, ti))
            faces.append((mat, corners))
        elif tag == 'usemtl':
            mat = ' '.join(parts[1:])
        elif tag == 'mtllib':
            mtllib = ' '.join(parts[1:])
    return np.array(pos, np.float64).reshape(-1, 3), np.array(uv, np.float64).reshape(-1, 2), faces, mtllib


# map_Kd options and how many values each takes (the file name is what follows them)
_MAP_OPTS = {'-blendu': 1, '-blendv': 1, '-boost': 1, '-mm': 2, '-o': 3, '-s': 3, '-t': 3,
             '-texres': 1, '-clamp': 1, '-bm': 1, '-imfchan': 1, '-type': 1, '-cc': 1}


def _map_file(rest):
    """The file of a map_* line after its options (it may contain spaces)."""
    toks = rest.split()
    i = 0
    while i < len(toks) and toks[i].startswith('-') and toks[i].lower() in _MAP_OPTS:
        n = _MAP_OPTS[toks[i].lower()]
        i += 1
        k = 0
        while k < n and i < len(toks):           # numbers / on / off / a channel letter
            if re.fullmatch(r'-?[\d.]+(e-?\d+)?|on|off|[rgbmlz]', toks[i], re.I):
                i += 1
                k += 1
            else:
                break
    return ' '.join(toks[i:]).strip().strip('"') or None


def parse_mtl(text):
    """{material: texture file (map_Kd, else map_Ka) or None}"""
    out, ka, cur = {}, {}, None
    for line in (text or '').splitlines():
        line = line.strip()
        parts = line.split(None, 1)
        if not parts:
            continue
        key = parts[0].lower()
        if key == 'newmtl':
            cur = parts[1].strip() if len(parts) > 1 else ''
            out[cur] = None
        elif cur is not None and len(parts) > 1 and key in ('map_kd', 'map_ka'):
            f = _map_file(parts[1])
            if key == 'map_kd':
                out[cur] = f
            else:
                ka[cur] = f
    for m, f in ka.items():
        if not out.get(m):
            out[m] = f
    return out


def find_file(name, dirs):
    """A file by the name an .obj/.mtl gives (Windows paths, any letter case): at that
    path, then by its file name in each folder and the folders right under it. -> path or None"""
    name = (name or '').strip().strip('"').replace(chr(92), '/')
    if not name:
        return None
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    base = name.split('/')[-1].lower()
    for d in dirs:
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for e in entries:
            if e.lower() == base and os.path.isfile(os.path.join(d, e)):
                return os.path.join(d, e)
        for e in entries:                         # one folder down (textures/, images/, ...)
            sub = os.path.join(d, e)
            if os.path.isdir(sub):
                try:
                    for f in os.listdir(sub):
                        if f.lower() == base and os.path.isfile(os.path.join(sub, f)):
                            return os.path.join(sub, f)
                except OSError:
                    pass
    return None


def _clone_texture(pieces, template, new_name, img, level_folder):
    """A new vkDMATexture: `template` (a Piece) renamed to new_name, pixels from img."""
    b = template.body
    off = template.data_off
    # the object name: u32 length + name + NUL, right before data_off
    old = template.name.encode('latin1') + b'\0'
    name_at = off - len(old) - 4
    assert struct.unpack_from('<I', b, name_at)[0] == len(old), 'texture header not recognised'
    nb = new_name.encode('latin1') + b'\0'
    body = b[:name_at] + struct.pack('<I', len(nb)) + nb + b[off:]
    q = vkstream.Piece()
    q.cls, q.name, q.body = 'vkDMATexture', new_name, body
    q.data_off = off - len(old) + len(nb)
    q.path = f'../rom/ps2/data/levels/{level_folder}/textures/{new_name.split("/")[-1]}'
    # encode the image into the copy (same size and format as the template)
    tmp = vkstream.join([q], None)
    ob = next(o for o in vk.objects(tmp) if o.cls == 'vkDMATexture')
    t = texture.parse(tmp, ob, end=len(tmp))      # no trailer here: the pixels run to the end
    tmp = texture.apply_patches(tmp, texture.encode(tmp, t, img))
    q.body = tmp
    return q


def _templates(level_pck, max_tex=None):
    """The level's 256-colour textures by size: {(w, h): Piece}. Sides above 256 (no level
    ships a square one) are made from the 256 one (_bigger_template) up to max_tex."""
    pcs, _ = vkstream.split(level_pck)
    ts, _bad = texture.textures(level_pck)
    by_name = {p.name: p for p in pcs if p.cls == 'vkDMATexture'}
    out = {}
    for t in ts:
        if t.psm == 0x13 and t.w == t.h and t.w in (32, 64, 128, 256) and t.name in by_name:
            out.setdefault((t.w, t.h), by_name[t.name])
    side = 512
    while max_tex and side <= min(max_tex, TEX_SIDES[-1]) and (256, 256) in out:
        out[(side, side)] = _bigger_template(out[(256, 256)], side)
        side *= 2
    return out


def _bigger_template(template, side):
    """A square 8-bit texture of `side` made from a 256 x 256 one: the vkDMATexture is a
    small header (width, height at +11), the palette, the mip count and the raw levels,
    with no other sizes in it, so the header and the levels are just written bigger.
    One level only (mip flag off): in PCSX2 the game drew a 512 x 512 texture of 256 KB but
    not one with its smaller levels (341 KB) nor a 1024 one - the shipped levels' biggest
    is 512 x 256 with levels (170 KB)."""
    tmp = template.body
    ob = next(o for o in vk.objects(vkstream.join([template], None)) if o.cls == 'vkDMATexture')
    t = texture.parse(tmp, ob, end=len(tmp))
    o0 = t.levels[0][2]
    n = 1
    tot, _sizes = texture._levels_size(side, side, 8, n)
    head = bytearray(tmp[:o0])
    struct.pack_into('<HH', head, ob.data_off + 11, side, side)
    head[o0 - 1] = n
    if n == 1:
        head[ob.data_off + 18] = 0          # the mip flag (05 on mip-mapped textures, 00 on single ones)
    q = vkstream.Piece()
    q.cls, q.name, q.path, q.data_off = template.cls, template.name, template.path, template.data_off
    q.body = bytes(head) + bytes(tot)
    return q


TEX_BUDGET = 3 * 1024 * 1024     # bytes of new textures (the PS2 has 32 MB for everything)
TEX_SIDES = (256, 512)            # the largest side a model's texture may keep (256 = the shipped levels' largest square)
RAMP = '__step_ramp__'            # pseudo material of the auto slopes
INVISIBLE = 'invisible_walls.rgba'


def _tri_areas(P, tris):
    T = np.array([[c[0] for c in t] for t in tris])
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2


def step_ramps(P, tris, max_h, run_per_h=3.0):
    """Invisible slopes over steps and low ledges. tris: [(i, j, k)] vertex indices of the
    solid triangles. A step = a near-vertical face no taller than max_h with a floor at
    its foot on one side and a floor at its top on the other; the slope runs from the top
    edge down to the lower floor, run_per_h units out per unit of height.
    -> [ (4, 3) corner arrays: top0, top1, bottom1, bottom0 ]"""
    if not tris:
        return []
    T = np.asarray(tris, np.int64)
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    N = np.cross(B - A, C - A)
    L = np.linalg.norm(N, axis=1)
    ok = L > 1e-9
    N[ok] /= L[ok, None]
    floor = ok & (np.abs(N[:, 2]) > 0.7)
    wall = ok & (np.abs(N[:, 2]) < 0.35)
    G = 4.0
    fl = np.where(floor)[0]
    lo = np.minimum(np.minimum(A, B), C)[:, :2]
    hi = np.maximum(np.maximum(A, B), C)[:, :2]
    grid = {}
    for i in fl:
        for gx in range(int(np.floor(lo[i, 0] / G)), int(np.floor(hi[i, 0] / G)) + 1):
            for gy in range(int(np.floor(lo[i, 1] / G)), int(np.floor(hi[i, 1] / G)) + 1):
                grid.setdefault((gx, gy), []).append(i)
    grid = {k: np.array(v) for k, v in grid.items()}

    def floor_z(x, y, zmax):
        """Height of the highest floor at (x, y) not above zmax, or None."""
        c = grid.get((int(np.floor(x / G)), int(np.floor(y / G))))
        if c is None:
            return None
        a, b, cc = A[c], B[c], C[c]
        v0, v1 = b[:, :2] - a[:, :2], cc[:, :2] - a[:, :2]
        v2 = np.array([x, y]) - a[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        good = np.abs(den) > 1e-12
        den = np.where(good, den, 1.0)
        u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        v = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        inside = good & (u >= -1e-4) & (v >= -1e-4) & (u + v <= 1 + 1e-4)
        z = a[:, 2] + u * (b[:, 2] - a[:, 2]) + v * (cc[:, 2] - a[:, 2])
        z = z[inside & (z <= zmax)]
        return float(z.max()) if len(z) else None

    out = []
    for i in np.where(wall)[0]:
        pts = np.array([A[i], B[i], C[i]])
        zmin, zmax = pts[:, 2].min(), pts[:, 2].max()
        if zmax - zmin < 0.1 or zmax - zmin > max_h * 1.05:
            continue
        nh = N[i, :2] / max(np.linalg.norm(N[i, :2]), 1e-9)
        t = np.array([-nh[1], nh[0]])
        c = pts[:, :2].mean(0)
        za = floor_z(*(c + nh * 0.6), zmax + 0.3)
        zb = floor_z(*(c - nh * 0.6), zmax + 0.3)
        if za is None or zb is None:
            continue
        low, high = min(za, zb), max(za, zb)
        dz = high - low
        if dz < 0.1 or dz > max_h or abs(high - zmax) > 0.35 or abs(low - zmin) > 0.35:
            continue
        out_dir = nh if za < zb else -nh
        sc = float(c @ t)
        sv = pts[:, :2] @ t
        s0, s1 = sv.min(), sv.max()
        if s1 - s0 < 0.05:
            continue
        run = max(dz * run_per_h, 0.5)

        def on_wall(sp):
            return c + t * (sp - sc)
        top0, top1 = on_wall(s0) - out_dir * 0.15, on_wall(s1) - out_dir * 0.15
        bot0, bot1 = on_wall(s0) + out_dir * run, on_wall(s1) + out_dir * run
        out.append(np.array([[*top0, high + 0.02], [*top1, high + 0.02], [*bot1, low], [*bot0, low]]))
    return out


def _base(n):
    return n.replace(chr(92), '/').split('/')[-1].lower()


NAMES = re.compile(rb'([A-Za-z0-9_./\\-]{3,})\x00')


def names_in(data):
    """Every NUL-terminated name in some bytes, as lower-case file names."""
    return {_base(m.group(1).decode('latin1')) for m in NAMES.finditer(data)}


def drop_old_textures(e, n_old, keep_names, new_names):
    """The world is replaced: the old materials (0..n_old-1, which must keep their numbers)
    are pointed at one small kept texture, and the textures only the old scenery used are
    removed. Kept: anything keep_names or the archive's other objects name, and new_names.
    -> (textures removed, KB freed)"""
    other = set(keep_names) | set(new_names)
    for p in e.pieces:
        if p.cls not in ('vkDMATexture', 'vkTrack', ''):
            other |= names_in(p.body)
    old = {_base(t) for info in e.track.mat_info[:n_old] for t in info['textures']}
    texp = [p for p in e.pieces if p.cls == 'vkDMATexture']
    drop = {id(p) for p in texp if _base(p.name) in old and _base(p.name) not in other}
    kept = [p for p in texp if id(p) not in drop and _base(p.name) not in new_names]
    if not drop or not kept:
        return 0, 0
    hold = min(kept, key=lambda p: len(p.body)).name.replace(chr(92), '/').split('/')[-1]
    for i in range(n_old):
        info = e.track.mat_info[i]
        flags = bytes.fromhex(info['flags'])
        raw, inf = TF.Track.make_material(hold, flags, tag=0xfffe)    # tag: never equal to a new one
        e.track.mat_raw[i], e.track.mat_info[i] = raw, inf
    kb = sum(len(p.body) for p in texp if id(p) in drop) // 1024
    e.pieces = [p for p in e.pieces if id(p) not in drop]
    e.ti = next(i for i, p in enumerate(e.pieces) if p.cls == 'vkTrack')
    return len(drop), kb


def build(level_pck, obj_text, mtl_text, images, *, up='y', scale=1.0, auto_collision=True,
          level_folder='custom', progress=None, mat_images=None, step_slopes=False, step_height=1.5,
          ref_archives=(), tex_budget=None, keep_names=None, max_tex=MAX_TEX, sun=None):
    """Replace the level's world geometry with the model. images: {texture file basename
    (lower case): PIL image}; mat_images: {material: (name, PIL image)} taken from a
    .blend (they win over the .mtl's files). step_slopes: invisible slopes over steps up
    to step_height. keep_names: texture names other files use (the props archive, the
    program); given, the old scenery's textures that nothing else names are removed to
    make room (drop_old_textures). -> (new XX.PCK bytes, report dict)"""
    P, UV, faces, _lib = parse_obj(obj_text)
    if not len(P) or not faces:
        raise ValueError('The .obj file has no faces')
    if up == 'y':                          # Blender's default export: (x, y-up, z) -> (x, -z, y)
        P = np.c_[P[:, 0], -P[:, 2], P[:, 1]]
    P = P * float(scale)
    mtl = parse_mtl(mtl_text)
    e = leveledit.LevelEdit(level_pck)
    report = {'triangles': 0, 'materials': 0, 'textures': 0, 'missing_textures': []}

    # triangles per material
    tris_by_mat = {}
    for mat, corners in faces:
        for k in range(1, len(corners) - 1):
            tris_by_mat.setdefault(mat, []).append((corners[0], corners[k], corners[k + 1]))
    # auto slopes over steps (solid triangles only), as an invisible material
    if auto_collision and step_slopes:
        solid = [(t[0][0], t[1][0], t[2][0]) for m, ts in tris_by_mat.items()
                 if not re.search(r'nocol|invisible', (m or '').lower()) for t in ts]
        quads = step_ramps(P, solid, float(step_height))
        if quads:
            base = len(P)
            P = np.vstack([P] + quads)
            rt = []
            for q in range(len(quads)):
                o = base + 4 * q
                rt += [((o, -1), (o + 1, -1), (o + 2, -1)), ((o, -1), (o + 2, -1), (o + 3, -1))]
            tris_by_mat[RAMP] = rt
        report['slopes'] = len(quads)
    have = set(vkstream.texture_names(e.pieces))
    if RAMP in tris_by_mat and INVISIBLE not in have:
        src = next((d for d in ref_archives if INVISIBLE in vkstream.texture_names(vkstream.split(d)[0])), None)
        if src is None:
            raise ValueError('No level has the invisible texture for the slopes')
        vkstream.copy_texture(e.pieces, src, INVISIBLE)
        have = set(vkstream.texture_names(e.pieces))
    # textures -> new vkDMATextures
    max_tex = max(32, min(int(max_tex or MAX_TEX), TEX_SIDES[-1]))
    if tex_budget is None:            # bigger pictures get more room (twice the budget from 512)
        tex_budget = TEX_BUDGET * (2 if max_tex > MAX_TEX else 1)
    temps = _templates(level_pck, max_tex)
    if not temps:
        raise ValueError('This level has no 256-colour square texture to use as a template')
    tex_of_mat = {RAMP: INVISIBLE} if RAMP in tris_by_mat else {}
    last_tex = max(i for i, p in enumerate(e.pieces) if p.cls == 'vkDMATexture')
    # each material's picture: from the .blend, else its map_Kd file
    src_of_mat, imgs, names, usage = {}, {}, {}, {}
    for mat in tris_by_mat:
        if mat == RAMP:
            continue
        k = img = None
        if mat_images and mat in mat_images:
            nm, img = mat_images[mat]
            k = 'blend:' + nm.lower()
        else:
            f = mtl.get(mat) if mat else None
            if f:
                nm = f.replace(chr(92), '/').split('/')[-1]
                k = nm.lower()
                img = images.get(k)
                if img is None and nm not in report['missing_textures']:
                    report['missing_textures'].append(nm)
        if img is None:
            tex_of_mat[mat] = None
            continue
        src_of_mat[mat] = k
        imgs[k], names[k] = img, nm
        usage[k] = usage.get(k, 0.0) + float(_tri_areas(P, tris_by_mat[mat]).sum())
    # sizes: as big as the picture (at most 256), then halved where they cover the least
    # ground until the new textures fit the memory budget
    sizes = sorted(s for s in (32, 64, 128, 256, 512) if (s, s) in temps)

    def fit(n):
        return max([s for s in sizes if s <= n] or [sizes[0]])
    side = {k: fit(min(max_tex, 1 << max(5, int(math.ceil(math.log2(max(im.size))))))) for k, im in imgs.items()}
    want = dict(side)

    def cost(n):
        return n * n + 1024
    while sum(cost(n) for n in side.values()) > tex_budget:
        cands = [k for k in side if side[k] > sizes[0]]
        if not cands:
            break
        k = max(cands, key=lambda k: side[k] ** 2 / (usage[k] + 1e-6))
        side[k] = fit(side[k] // 2)
    report['texture_kb'] = sum(cost(n) for n in side.values()) // 1024
    report['textures_reduced'] = sum(1 for k in side if side[k] < want[k])
    made = {}
    for mat, k in src_of_mat.items():
        if k in made:
            tex_of_mat[mat] = made[k]
            continue
        stem = re.sub(r'[^a-z0-9_]+', '_', os.path.splitext(names[k])[0].lower())[:24] or 'tex'
        key = f'obj_{stem}.rgb'
        n = 2
        while key in have:
            key = f'obj_{stem}{n}.rgb'
            n += 1
        piece = _clone_texture(e.pieces, temps[(side[k], side[k])], '../textures/' + key, imgs[k], level_folder)
        last_tex += 1
        e.pieces.insert(last_tex, piece)
        have.add(key)
        made[k] = key
        tex_of_mat[mat] = key
        report['textures'] += 1
    # an untextured material gets a plain light-grey texture of its own
    plain = None
    if any(tex_of_mat.get(m) is None for m in tris_by_mat):
        from PIL import Image
        side = min(w for (w, _h) in temps)
        key = 'obj_plain.rgb'
        if key not in have:
            last_tex += 1
            e.pieces.insert(last_tex, _clone_texture(e.pieces, temps[(side, side)], '../textures/' + key,
                                                     Image.new('RGBA', (side, side), (178, 178, 172, 255)), level_folder))
            have.add(key)
        plain = key
    e.ti = next(i for i, p in enumerate(e.pieces) if p.cls == 'vkTrack')

    # cells
    cells = {}
    for mat, tris in tris_by_mat.items():
        for tri in tris:
            c = P[[tri[0][0], tri[1][0], tri[2][0]]].mean(0)
            key = (int(math.floor(c[0] / CELL)), int(math.floor(c[1] / CELL)))
            cells.setdefault(key, {}).setdefault(mat, []).append(tri)
    # materials, numbered in order of first use while walking the cells
    mat_index = {}
    base_mats = len(e.track.mat_info)

    def material(mat):
        if mat in mat_index:
            return mat_index[mat]
        tex = tex_of_mat.get(mat) or plain
        if mat == RAMP:
            surf = 15
        elif not auto_collision or re.search(r'nocol|invisible', (mat or '').lower()):
            surf = -1                    # drive through (the triangles stay in the collision tree)
        else:
            surf = guess_surface(f'{mat} {tex_of_mat.get(mat) or ""}')
        raw, info = TF.Track.make_material(tex, struct.pack('<i', surf) + b'\0' * 4)
        mat_index[mat] = e.track.add_material(raw, info)
        return mat_index[mat]

    groups = []
    order = sorted(cells, key=lambda k: (k[1], k[0] if k[1] % 2 == 0 else -k[0]))   # snake walk
    for key in order:
        cm = cells[key]
        known = sorted((m for m in cm if m in mat_index), key=lambda m: mat_index[m])
        new = [m for m in cm if m not in mat_index]
        meshes = []
        for mat in known + new:
            mi = material(mat)
            tris = cm[mat]
            v = np.zeros(len(tris) * 3, TF.VDT)
            pts = np.array([[P[c[0]] for c in t] for t in tris], np.float64).reshape(-1, 3)
            v['p'] = pts
            uvs = np.array([[UV[c[1]] if c[1] >= 0 and c[1] < len(UV) else (0.0, 0.0) for c in t] for t in tris],
                           np.float64).reshape(-1, 2)
            v['uv'][:, 0] = uvs[:, 0]
            v['uv'][:, 1] = uvs[:, 1]            # the game's V runs up the picture, like OBJ's
            a, b, c = pts[0::3], pts[1::3], pts[2::3]
            fn = np.cross(b - a, c - a)
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-9)
            if sun:                              # lit by the level's sun (leveledit.sun_colours)
                v['c'][:, :3] = np.repeat(leveledit.sun_colours(fn, sun), 3, axis=0)
            else:
                shade = np.clip(0.55 + 0.45 * np.abs(fn[:, 2]), 0.35, 1.0)
                col = (np.repeat(shade, 3)[:, None] * 0x80).astype(np.uint8)
                v['c'][:, :3] = col
            v['c'][:, 3] = 0x80
            # every triangle stays in the collision tree, as in the shipped levels (a group
            # without any crashes the game's ray tests); not-solid = surface -1 above
            meshes.append(TF.Mesh(mi, [3] * len(tris), v, collide=True))
            report['triangles'] += len(tris)
        groups += leveledit._split_groups(meshes)
    if not groups:
        raise ValueError('Nothing to build')
    if keep_names is not None:
        n, kb = drop_old_textures(e, base_mats, keep_names, set(have) - set(vkstream.texture_names(
            vkstream.split(level_pck)[0])) | {INVISIBLE})
        report['old_textures_removed'], report['freed_kb'] = n, kb
    e.track.groups = groups
    for gi in range(len(groups)):
        e.track.mark(gi)
    e._pending = []
    nd = e._commit()
    report['materials'] = len(mat_index)
    report['groups'] = len(groups)
    report['new_materials_from'] = base_mats
    lo, hi = P.min(0), P.max(0)
    report['bbox'] = [lo.round(1).tolist(), hi.round(1).tolist()]
    return nd, report


def spawn_point(level_pck):
    """A start position on the model: on the floor height that most of the model's floor
    area shares (the ground, not a roof), nearest the middle. Only upward-facing triangles
    of solid surfaces count (not drive-through -1 / invisible walls -2). -> (x, y, z)"""
    e = leveledit.LevelEdit(level_pck)
    solid = {i for i, info in enumerate(e.track.mat_info) if leveledit._flag_surface(info['flags']) not in (-1, -2)}
    C, A, Z = [], [], []
    for g in e.track.groups:
        for m in g.meshes:
            p = m.v['p'].astype(np.float64)
            k = 0
            for n in m.lens:
                for t in range(n - 2):
                    tri = p[k + t:k + t + 3]
                    nrm = np.cross(tri[1] - tri[0], tri[2] - tri[0])
                    ar = np.linalg.norm(nrm)
                    if m.mat in solid and ar > 1e-6 and abs(nrm[2]) / ar > 0.7:
                        C.append(tri.mean(0))
                        A.append(ar / 2)
                k += n
    if not C:                                  # no floor at all: the middle of everything
        P = np.concatenate([m.v['p'] for g in e.track.groups for m in g.meshes]).astype(np.float64)
        c = (P.min(0) + P.max(0)) / 2
        return float(c[0]), float(c[1]), float(P[:, 2].max()) + 1.0
    C, A = np.array(C), np.array(A)
    bins = np.round(C[:, 2]).astype(int)
    levels, inv = np.unique(bins, return_inverse=True)
    z0 = levels[np.argmax(np.bincount(inv, weights=A))]
    on = np.abs(C[:, 2] - z0) < 1.5
    c = (C[:, :2].min(0) + C[:, :2].max(0)) / 2
    d = np.hypot(C[:, 0] - c[0], C[:, 1] - c[1])
    d[~on] = np.inf
    top = C[int(np.argmin(d))]
    return float(top[0]), float(top[1]), float(top[2]) + 1.0


def hide_props(level_d):
    """Every prop placement shrunk to nothing far below the map (the slot's old signs,
    trees and lamps). -> (bytes, count)"""
    b = bytearray(level_d)
    n = 0
    for name, ob in models.models_in(level_d).items():
        if not name.lower().endswith('_ext.vk'):
            continue
        r = models.read_model(level_d, ob)
        for ref in (r['refs'] if r else []):
            M = np.eye(4) * 0.001
            M[3] = [0, 0, -5000, 1]
            struct.pack_into('<16f', b, ref['moff'], *M.astype(np.float32).ravel().tolist())
            n += 1
    return bytes(b), n


def clear_water(d):
    """All water cells off, in a .WTR or the copy inside a level archive."""
    n = 0
    for i, g in enumerate(water.parse(d)):
        d = water.set_mask(d, i, np.zeros((g['H'], g['W']), np.uint8))
        n += 1
    return d, n


def read_files(obj_path):
    """The .obj, its .mtl (mtllib, else <name>.mtl beside it) and the textures it names
    (find_file: Windows paths and any letter case are fine, next to the .mtl / .obj or one
    folder down). -> (obj_text, mtl_text, {texture basename lower: PIL image}, [not found])"""
    from PIL import Image
    folder = os.path.dirname(os.path.abspath(obj_path))
    with open(obj_path, encoding='utf-8', errors='replace') as f:
        obj_text = f.read()
    _P, _UV, _F, mtllib = parse_obj_header(obj_text)
    mtl_text, mtl_dir = '', folder
    for c in ([mtllib] if mtllib else []) + [os.path.splitext(os.path.basename(obj_path))[0] + '.mtl']:
        p = find_file(c, [folder])
        if p:
            with open(p, encoding='utf-8', errors='replace') as f:
                mtl_text = f.read()
            mtl_dir = os.path.dirname(p)
            break
    images, missing = {}, []
    dirs = [mtl_dir] + ([folder] if folder != mtl_dir else [])
    # a material without a texture line (Blender writes none for a packed image or one not
    # wired straight to Base Color): an image named like the material, if there is one
    named = parse_mtl(mtl_text)
    extra = []
    for mat in dict.fromkeys(re.findall(r'^usemtl (.+?)\s*$', obj_text, re.M)):
        if named.get(mat):
            continue
        stem = re.sub(r'\.\d{3}$', '', mat)
        for cand in dict.fromkeys([mat, stem, stem.replace(' ', '_')]):
            p = next((q for ext in ('.png', '.jpg', '.jpeg', '.tga', '.bmp', '.tif', '.tiff')
                      for q in [find_file(cand + ext, dirs)] if q), None)
            if p:
                extra.append(f'newmtl {mat}\nmap_Kd {p}')
                break
    if extra:
        mtl_text = (mtl_text or '') + '\n' + '\n'.join(extra) + '\n'
    for tex in {t for t in parse_mtl(mtl_text).values() if t}:
        base = tex.replace(chr(92), '/').split('/')[-1]
        p = find_file(tex, dirs)
        try:
            images[base.lower()] = Image.open(p).convert('RGBA') if p else None
        except Exception:      # noqa: BLE001
            images[base.lower()] = None
        if images[base.lower()] is None:
            del images[base.lower()]
            missing.append(base)
    return obj_text, mtl_text, images, missing


def parse_obj_header(text):
    """Only the mtllib line (cheap): -> (None, None, None, mtllib)"""
    for line in text.splitlines():
        line = line.strip()
        if line[:7].lower() == 'mtllib' + ' ' or line[:7].lower() == 'mtllib' + chr(9):
            return None, None, None, line[7:].strip()
    return None, None, None, None


# ---------------------------------------------------------------- textures packed in a .blend
_BLEND_SCRIPT = r"""
import bpy, json, os, shutil, sys
args = json.load(open(sys.argv[sys.argv.index('--') + 1]))
out, want = args['out'], set(args['materials'])
res, saved = {}, {}
for m in bpy.data.materials:
    key = m.name if m.name in want else (m.name.replace(' ', '_') if m.name.replace(' ', '_') in want else None)
    if key is None or not m.use_nodes or not m.node_tree:
        continue
    img = None
    for n in m.node_tree.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            sk = n.inputs.get('Base Color')
            if sk and sk.is_linked and sk.links[0].from_node.type == 'TEX_IMAGE':
                img = sk.links[0].from_node.image
    if img is None:
        img = next((n.image for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
    if img is None:
        continue
    if img.name not in saved:
        fn = '%04d_%s' % (len(saved), ''.join(c if c.isalnum() or c in '._-' else '_' for c in img.name))
        if not fn.lower().endswith(('.png', '.jpg', '.jpeg', '.tga', '.bmp')):
            fn += '.png'
        dst = os.path.join(out, fn)
        try:
            src = bpy.path.abspath(img.filepath) if img.filepath else ''
            if img.packed_file:
                with open(dst, 'wb') as f:
                    f.write(img.packed_file.data)
            elif src and os.path.isfile(src):
                shutil.copyfile(src, dst)
            else:
                img.save_render(dst)
        except Exception as ex:
            print('SHS_FAIL', img.name, ex)
            continue
        saved[img.name] = fn
    res[key] = saved[img.name]
with open(os.path.join(out, 'materials.json'), 'w') as f:
    json.dump(res, f)
print('SHS_OK', len(res), len(saved))
"""


def find_blender(setting=None):
    """Path of Blender: the setting, else the newest install found, else None."""
    import glob
    import shutil
    import sys
    if setting and os.path.isfile(setting):
        return setting
    if sys.platform == 'win32':
        roots = [os.environ.get('ProgramFiles', r'C:\Program Files'), os.environ.get('ProgramFiles(x86)', '')]
        found = []
        for r in roots:
            if r:
                found += glob.glob(os.path.join(r, 'Blender Foundation', '*', 'blender.exe'))
        steam = os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'Steam', 'steamapps', 'common', 'Blender', 'blender.exe')
        if os.path.isfile(steam):
            found.append(steam)

        def ver(pth):
            m = re.search(r'(\d+)\.(\d+)', pth)
            return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        if found:
            return max(found, key=ver)
    elif sys.platform == 'darwin':
        mac = '/Applications/Blender.app/Contents/MacOS/Blender'
        if os.path.isfile(mac):
            return mac
    w = shutil.which('blender')
    if w:
        return w
    if sys.platform.startswith('linux'):       # Snap and Flatpak installs (their launchers)
        for c in ('/snap/bin/blender', '/var/lib/flatpak/exports/bin/org.blender.Blender',
                  os.path.expanduser('~/.local/share/flatpak/exports/bin/org.blender.Blender')):
            if os.path.isfile(c) and os.access(c, os.X_OK):
                return c
    return None


def blend_of(obj_path, mtl_text):
    """The .blend the model was exported from, when Blender named it in the .mtl and it
    sits beside the .obj (or one folder up)."""
    m = re.search(r"MTL File: '([^']+\.blend)'", mtl_text or '')
    if not m:
        return None
    folder = os.path.dirname(os.path.abspath(obj_path))
    for d in (folder, os.path.dirname(folder)):
        pth = os.path.join(d, m.group(1))
        if os.path.isfile(pth):
            return pth
    return None


def blend_textures(blender, blend_path, materials, out_dir, timeout=1800):
    """Each material's image saved out of a .blend by Blender (packed images written as
    they are). Kept in out_dir and reused while newer than the .blend.
    -> {material: (image file name, PIL image)}"""
    import json
    import subprocess
    import tempfile
    from PIL import Image
    os.makedirs(out_dir, exist_ok=True)
    mp = os.path.join(out_dir, 'materials.json')
    fresh = os.path.isfile(mp) and os.path.getmtime(mp) >= os.path.getmtime(blend_path)
    if fresh:
        with open(mp) as f:
            have = json.load(f)
        fresh = all(m in have for m in materials if m)
    if not fresh:
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, 'shs_blend.py')
            ap = os.path.join(tmp, 'args.json')
            with open(sp, 'w') as f:
                f.write(_BLEND_SCRIPT)
            with open(ap, 'w') as f:
                json.dump({'out': out_dir, 'materials': sorted(m for m in materials if m)}, f)
            r = subprocess.run([blender, '-b', '--factory-startup', blend_path, '--python', sp, '--', ap],
                               capture_output=True, text=True, timeout=timeout, errors='replace')
            if 'SHS_OK' not in (r.stdout or ''):
                tail = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-3:]
                raise RuntimeError('Blender could not read the textures: ' + ' / '.join(tail))
        with open(mp) as f:
            have = json.load(f)
    out, cache = {}, {}
    for mat, fn in have.items():
        if fn not in cache:
            try:
                cache[fn] = Image.open(os.path.join(out_dir, fn)).convert('RGBA')
            except Exception:      # noqa: BLE001
                cache[fn] = None
        if cache[fn] is not None:
            out[mat] = (fn, cache[fn])
    return out
