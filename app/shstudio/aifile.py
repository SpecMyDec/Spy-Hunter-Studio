"""Spy Hunter .AI files: the road graph the AI drives on, read and written whole.

Layout (from ShPathSegment::read / ShLane::read / connectPaths / vkLineSpline::read):

    u16 version (7), u16 segment count
    segment x count:
        str name ("ShTrackNode1"), u16 type (0-7), u16 flag (version >= 4),
        u16 lane count, lane x n:
            u16 direction + 1, u16 index, u16 debug (non-zero in Venice: then [u16 if version >= 5] f64)
            line: str name, f32 length, u16 n, n x (xyz, dir xyz, f32 step to the next point)
        u16 bound count, bound x m: left xyz, right xyz (centimetres), f32
        u16 civilian density + 1, u16 enemy density + 1
    links: per segment: str name, u16 k, k x str (the segments after it)
    lane links: per lane of each segment: str name, u16 k, k x str (the lanes after it)
    the rest: the spline bank (free lines for spline movers, targets and the level-intro
    camera with its key blocks), kept as raw bytes

str = u16 length (with the NUL) + bytes + NUL.
"""
import math
import re
import struct


class Reader:
    def __init__(self, d, p=0):
        self.d, self.p = d, p

    def u16(self):
        v = struct.unpack_from('<H', self.d, self.p)[0]
        self.p += 2
        return v

    def f32(self, n=1):
        v = struct.unpack_from(f'<{n}f', self.d, self.p)
        self.p += 4 * n
        return v if n > 1 else v[0]

    def s(self):
        n = self.u16()
        t = self.d[self.p:self.p + n]
        self.p += n
        return t.rstrip(b'\0').decode('latin1')


class W:
    def __init__(self):
        self.b = bytearray()

    def u16(self, v):
        self.b += struct.pack('<H', v)

    def f32(self, *v):
        self.b += struct.pack(f'<{len(v)}f', *v)

    def s(self, t):
        e = t.encode('latin1') + b'\0'
        self.u16(len(e))
        self.b += e


def _line(r):
    name = r.s()
    length = r.f32()
    n = r.u16()
    pts = [list(r.f32(7)) for _ in range(n)]
    return {'name': name, 'length': length, 'points': pts}


def parse(d):
    r = Reader(d)
    ver = r.u16()
    count = r.u16()
    segs = []
    for _ in range(count):
        sg = {'name': r.s(), 'type': r.u16(), 'flag': r.u16() if ver >= 4 else 0, 'lanes': []}
        for _ in range(r.u16()):
            ln = {'dir': r.u16(), 'index': r.u16()}
            dbg = r.u16()
            extra = b''
            if dbg:                 # Venice: a debug block (printed by the game, otherwise unused)
                k = (2 if ver >= 5 else 0) + 8
                extra = bytes(r.d[r.p:r.p + k])
                r.p += k
            ln['debug'] = (dbg, extra)
            ln.update(_line(r))
            sg['lanes'].append(ln)
        sg['bounds'] = [list(r.f32(7)) for _ in range(r.u16())]
        sg['civil'] = r.u16()
        sg['enemy'] = r.u16()
        segs.append(sg)
    links = {}
    for _ in range(count):
        n = r.s()
        links[n] = [r.s() for _ in range(r.u16())]
    lane_links = {}
    for sg in segs:
        for _ in sg['lanes']:
            n = r.s()
            lane_links[n] = [r.s() for _ in range(r.u16())]
    return {'version': ver, 'segments': segs, 'links': links, 'lane_links': lane_links,
            'bank': bytes(d[r.p:]), 'bank_offset': r.p}


def write(ai):
    w = W()
    w.u16(ai['version'])
    w.u16(len(ai['segments']))
    for sg in ai['segments']:
        w.s(sg['name'])
        w.u16(sg['type'])
        if ai['version'] >= 4:
            w.u16(sg['flag'])
        w.u16(len(sg['lanes']))
        for ln in sg['lanes']:
            w.u16(ln['dir'])
            w.u16(ln['index'])
            dbg, extra = ln.get('debug', (0, b''))
            w.u16(dbg)
            w.b += extra
            w.s(ln['name'])
            w.f32(ln['length'])
            w.u16(len(ln['points']))
            for p in ln['points']:
                w.f32(*p)
        w.u16(len(sg['bounds']))
        for b in sg['bounds']:
            w.f32(*b)
        w.u16(sg['civil'])
        w.u16(sg['enemy'])
    for sg in ai['segments']:
        w.s(sg['name'])
        nxt = ai['links'].get(sg['name'], [])
        w.u16(len(nxt))
        for n in nxt:
            w.s(n)
    for sg in ai['segments']:
        for ln in sg['lanes']:
            w.s(ln['name'])
            nxt = ai['lane_links'].get(ln['name'], [])
            w.u16(len(nxt))
            for n in nxt:
                w.s(n)
    return bytes(w.b) + ai['bank']


# ---------------------------------------------------------------- editing
SEG_RE = re.compile(rb'ShTrackNode[0-9]+')

# The segments the game program really looks up, per level, and what for (tools/segxref.py
# over SLUS_200.56): the level class (constructor = level setup, initStartPositions,
# initEntities, placeBarrels), ShPlayer::fixPaths (a switch on the level number), the
# G-6155 (France 1) and the White Rabbit (Key West 2). A lookup that finds nothing leaves a
# null the game then uses, so these names must stay; any other segment can go.
_S, _E, _F, _B = 'level setup', 'level enemies / scripted objects', 'player path fix', 'barrels'
NEEDED = {
    'PG1': {1: _S + ', start positions', 2: _F, 3: _E, 4: _E, 5: _E + ', start positions', 6: 'start positions',
            9: _E + ', ' + _B, 10: _E, 11: 'start positions', 12: _S + ', ' + _E},
    'PG2': {1: _S + ', start positions', 2: _F, 3: _E, 9: _E + ', ' + _B, 11: 'start positions', 12: _S},
    'GE1': {1: _S, 25: _E, 31: _S, 107: _E},
    'GE2': {25: _E, 77: _S, 122: _E},
    'VE1': {1: _S},
    'VE2': {16: _F, 19: _F, 36: _F, 37: _F, 52: _S},
    'KW1': {1: _S},
    'KW2': {287: _F + ', White Rabbit', 289: _F + ', White Rabbit', 290: 'White Rabbit', 291: 'White Rabbit',
            293: 'White Rabbit', 305: _S, 318: _S, 328: _S, 346: _S, 347: 'White Rabbit', 348: 'White Rabbit',
            349: 'White Rabbit', 355: _S, 371: _S, 390: _S, 393: _S, 445: _S},
    'FR1': {3: 'G-6155', 10: 'G-6155', 13: 'G-6155', 15: 'G-6155', 20: _F, 41: 'G-6155', 44: 'G-6155',
            45: 'G-6155', 46: 'G-6155', 49: _S + ', ' + _E, 50: _E, 52: 'G-6155', 53: _F},
    'FR2': {24: _E, 36: _F, 39: _F, 49: _F, 56: _F, 57: _S},
    'PAN1': {1: _S + ', ' + _E, 2: _F, 3: _F},
    'PAN2': {19: _S + ', ' + _E},
    'EN2': {1: _S, **{n: _E for n in (8, 35, 38, 54, 55, 57, 60, 61, 62, 65, 70, 73, 74)}},
    'TEST': {1: _S},                   # the 15th mission: a Key West 1 level class
    'MID': {1: _S, 61: 'start positions', 65: 'start positions', 70: _F,
            **{n: _E for n in (38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 55, 57, 58,
                               90, 91, 92, 93, 94, 95, 96)}},
}


def needed(code):
    """{segment name: what the game uses it for} for a level folder."""
    code = str(code).upper()
    if re.fullmatch(r'T\d{3}', code):          # more custom levels: the same class as TEST
        code = 'TEST'
    return {f'ShTrackNode{n}': why for n, why in NEEDED.get(code, {}).items()}


def required_names(elf, orig_ai, code=None):
    """Segment names the game program looks up for this level, of those the level ships.
    With the level code: the real per-level lookups (NEEDED). Without: every ShTrackNode
    name in the program (the old, far too wide rule)."""
    if code is not None and (str(code).upper() in NEEDED or re.fullmatch(r'T\d{3}', str(code).upper())):
        used = set(needed(code))
    else:
        used = {m.group().decode() for m in SEG_RE.finditer(elf)}
    return [s['name'] for s in orig_ai['segments'] if s['name'] in used]


def lane_points(xyz):
    """[(x, y, z)] -> the game's points: xyz, unit direction to the next point (the last
    keeps the one before), step to the next point (0 on the last). -> (points, length)"""
    P = [tuple(float(v) for v in p[:3]) for p in xyz]
    out, total = [], 0.0
    for i, p in enumerate(P):
        if i + 1 < len(P):
            q = P[i + 1]
            d = (q[0] - p[0], q[1] - p[1], q[2] - p[2])
            L = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
            u = (d[0] / L, d[1] / L, d[2] / L) if L > 1e-6 else (tuple(out[-1][3:6]) if out else (0.0, 1.0, 0.0))
            out.append([*p, *u, L])
            total += L
        else:
            u = tuple(out[-1][3:6]) if out else (0.0, 1.0, 0.0)
            out.append([*p, *u, 0.0])
    return out, total


def bounds_for(points, width):
    """Road edges at every point: left and right of the line, `width` apart, level across
    (centimetres, as the file holds them), plus a copy of the last like the shipped files."""
    out = []
    h = width / 2.0
    for p in points:
        dx, dy = p[3], p[4]
        n = math.hypot(dx, dy) or 1.0
        lx, ly = -dy / n * h, dx / n * h            # left = the direction turned +90 degrees
        out.append([(p[0] + lx) * 100, (p[1] + ly) * 100, p[2] * 100,
                    (p[0] - lx) * 100, (p[1] - ly) * 100, p[2] * 100, 0.0])
    if out:
        out.append(list(out[-1]))
    return out


def bounds_width(sg):
    """The segment's typical road width (median edge-to-edge distance)."""
    w = sorted(math.dist(b[0:3], b[3:6]) / 100.0 for b in sg['bounds'])
    return round(w[len(w) // 2], 2) if w else 12.0


def to_client(ai, required=()):
    """The road graph for the 3D editor (points as xyz only)."""
    segs = []
    for sg in ai['segments']:
        segs.append({'name': sg['name'], 'type': sg['type'], 'civil': sg['civil'], 'enemy': sg['enemy'],
                     'width': bounds_width(sg), 'next': list(ai['links'].get(sg['name'], [])),
                     'bounds': [[v / 100 for v in b[:6]] for b in sg['bounds']],
                     'lanes': [{'name': ln['name'], 'points': [p[:3] for p in ln['points']]} for ln in sg['lanes']],
                     'required': sg['name'] in required})
    return {'segments': segs, 'required': list(required)}


def _num(name):
    m = re.search(r'(\d+)$', name)
    return int(m.group(1)) if m else 0


def from_client(orig, segs, required=()):
    """Build the .AI from the editor's segments. Each: name ('' for a new one), type,
    civil, enemy, width, next [names], lanes [{name, points xyz}], changed (its lines or
    width were edited: points are rebuilt; an unchanged segment keeps its bytes), rebound
    (road edges rebuilt from the first lane and the width; default yes - a road of several
    lanes keeps its own edges unless the width was changed). The spline bank (spline movers, targets, the intro camera) stays as it is.
    -> new file bytes"""
    old = {s['name']: s for s in orig['segments']}
    bank_names = {m.group().decode() for m in re.finditer(rb'lineSplineNode[0-9]+', orig['bank'])}
    taken_lanes = bank_names | {ln['name'] for s in orig['segments'] for ln in s['lanes']}
    nl = [max([_num(n) for n in taken_lanes] + [0])]
    ns = [max([_num(s['name']) for s in orig['segments']] + [0])]

    def new_lane():
        nl[0] += 1
        return f'lineSplineNode{nl[0]}'

    names = [s.get('name') or '' for s in segs]
    given = [n for n in names if n]
    if len(set(given)) != len(given):
        raise ValueError('two road segments have the same name')
    for i, n in enumerate(names):
        if not n:
            ns[0] += 1
            while f'ShTrackNode{ns[0]}' in given:
                ns[0] += 1
            names[i] = f'ShTrackNode{ns[0]}'
    missing = [r for r in required if r not in names]
    if missing:
        raise ValueError('the game program needs these segments of this level: ' + ', '.join(missing))
    out_segs, lane_of, used_lanes = [], {}, set()
    for s, name in zip(segs, names):
        o = old.get(s.get('name') or '')
        if o is not None and not s.get('changed'):
            sg = dict(o)
            sg['type'], sg['civil'], sg['enemy'] = int(s['type']), int(s['civil']), int(s['enemy'])
        else:
            lanes = []
            for k, ln in enumerate(s['lanes']):
                if not ln['points']:
                    raise ValueError(f'{name}: a line without points')
                lname = ln.get('name') or ''
                if not lname or lname in used_lanes or lname in bank_names:
                    lname = new_lane()
                pts, L = lane_points(ln['points'])
                od = next((x for x in o['lanes'] if x['name'] == lname), None) if o is not None else None
                lanes.append({'dir': od['dir'] if od else 1, 'index': od['index'] if od else k,
                              'debug': od.get('debug', (0, b'')) if od else (0, b''),
                              'name': lname, 'length': L, 'points': pts})
                used_lanes.add(lname)
            if not lanes:
                raise ValueError(f'{name}: no line')
            sg = {'name': name, 'type': int(s['type']), 'flag': o['flag'] if o is not None else 0, 'lanes': lanes,
                  'bounds': (bounds_for(lanes[0]['points'], float(s.get('width') or 12.0))
                             if o is None or s.get('rebound', True) else o['bounds']),
                  'civil': int(s['civil']), 'enemy': int(s['enemy'])}
        for ln in sg['lanes']:
            used_lanes.add(ln['name'])
        lane_of[name] = sg['lanes']
        out_segs.append(sg)
    links = {}
    for s, name in zip(segs, names):
        links[name] = [t for t in s.get('next', []) if t in lane_of and t != name]
    # lane links: a lane keeps the links it had (to lanes still on a linked segment; in
    # roads of several lanes not every lane goes on to every next segment); a segment link
    # that is new gives each lane a link to the next segment's lane starting nearest its end
    lane_links = {}
    all_lanes = {ln['name'] for v in lane_of.values() for ln in v}
    for s, name in zip(segs, names):
        was = set(orig['links'].get(s.get('name') or '', [])) if (s.get('name') or '') in old else set()
        for ln in lane_of[name]:
            prev = orig['lane_links'].get(ln['name'], [])
            targets = [x for x in prev if x in all_lanes]     # (some go to a lane of an unlinked segment)
            for t in links[name]:
                if t in was and any(c['name'] in prev for c in lane_of[t]):
                    continue
                if t in was and ln['name'] in orig['lane_links']:
                    continue            # an old link this lane never took
                end = ln['points'][-1][:3]
                best = min(lane_of[t], key=lambda c: math.dist(end, c['points'][0][:3]))['name']
                if best not in targets:
                    targets.append(best)
            lane_links[ln['name']] = targets
    data = write({'version': orig['version'], 'segments': out_segs, 'links': links,
                  'lane_links': lane_links, 'bank': orig['bank']})
    parse(data)                       # it reads back
    return data


# ---------------------------------------------------------------- Blender (OBJ polylines)
def to_obj(ai):
    """Every lane as an OBJ object of one polyline, named after its segment (a second
    lane: <segment>.lane2). Y up like the Studio's level export (v x z -y), so the lines
    sit on the road when both are imported into Blender."""
    out = ['# Satcom AI driving lines: one object per road segment, drawn in the\n'
           '# direction the AI drives. Edit them as curves or edges, keep the names, export OBJ\n'
           '# (Y up) and import back. New objects become new segments.\n']
    base = 1
    for sg in ai['segments']:
        out.append(f'# {sg["name"]}: type {sg["type"]}, width {bounds_width(sg)}, leads to '
                   f'{" ".join(ai["links"].get(sg["name"], [])) or "nothing"}\n')
        for k, ln in enumerate(sg['lanes']):
            out.append(f'o {sg["name"]}' + (f'.lane{k + 1}' if k else '') + '\n')
            out.append(''.join(f'v {p[0]:.4f} {p[2]:.4f} {-p[1]:.4f}\n' for p in ln['points']))
            n = len(ln['points'])
            if n > 1:
                out.append('l ' + ' '.join(str(base + i) for i in range(n)) + '\n')
            base += n
    return ''.join(out)


def _chains(V, edges):
    """Edges (Blender writes a curve as loose 2-vertex edges, or one polyline) -> the
    longest path through them, in vertex order."""
    from collections import defaultdict
    adj = defaultdict(list)
    for a, b in edges:
        if a != b:
            adj[a].append(b)
            adj[b].append(a)
    if not adj:
        return []
    ends = sorted(v for v in adj if len(adj[v]) == 1)
    start = ends[0] if ends else min(adj)
    path, seen, cur = [start], {start}, start
    while True:
        nxt = next((n for n in adj[cur] if n not in seen), None)
        if nxt is None:
            break
        path.append(nxt)
        seen.add(nxt)
        cur = nxt
    return path


def parse_obj_lines(text):
    """{object name: [game xyz]} from an OBJ of polylines (v x z -y back to x y z)."""
    V, objs, cur = [], {}, None
    for line in text.splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == 'v' and len(p) >= 4:
            x, y, z = float(p[1]), float(p[2]), float(p[3])
            V.append((x, -z, y))
        elif p[0] in ('o', 'g') and len(p) > 1:
            cur = ' '.join(p[1:])
            objs.setdefault(cur, [])
        elif p[0] == 'l' and len(p) >= 3:
            idx = [int(t.split('/')[0]) for t in p[1:]]
            idx = [i - 1 if i > 0 else len(V) + i for i in idx]
            objs.setdefault(cur or 'line', []).extend(zip(idx, idx[1:]))
    return {n: [V[i] for i in _chains(V, e)] for n, e in objs.items() if e}


def resample(P, spacing=30.0, turn_deg=6.0, min_step=6.0):
    """A dense polyline (a Blender curve) -> points like the game's: one where the line
    has turned turn_deg, at least min_step on, or gone `spacing` units; the ends kept."""
    if len(P) < 3:
        return [list(p) for p in P]
    out, run, last = [list(P[0])], 0.0, None
    for i in range(1, len(P)):
        a, b = P[i - 1], P[i]
        run += math.dist(a, b)
        d = math.atan2(b[1] - a[1], b[0] - a[0])
        if last is None:
            last = d
        t = abs(d - last)
        t = min(t, 2 * math.pi - t)
        if i == len(P) - 1 or run >= spacing or (t > math.radians(turn_deg) and run >= min_step):
            out.append(list(b))
            run, last = 0.0, d
    return out


class Ground:
    """Heights of the level's solid surfaces under a point (vertical ray, nearest to the
    given height), with the triangles bucketed in 32-unit cells."""

    def __init__(self, level_pck):
        import numpy as np
        from . import leveledit
        e = leveledit.LevelEdit(level_pck)
        solid = {i for i, info in enumerate(e.track.mat_info) if leveledit._flag_surface(info['flags']) not in (-1, -2)}
        T = []
        for g in e.track.groups:
            for m in g.meshes:
                if m.mat not in solid or not m.collide:
                    continue
                p = m.v['p'].astype(np.float64)
                k = 0
                for n in m.lens:
                    for t in range(n - 2):
                        if k + t not in m.skip:          # (left out of collision)
                            T.append(p[k + t:k + t + 3])
                    k += n
        self.np = np
        self.T = np.array(T) if T else np.zeros((0, 3, 3))
        self.cells = {}
        C = 32.0
        if len(self.T):
            lo = np.floor(self.T[:, :, :2].min(1) / C).astype(int)
            hi = np.floor(self.T[:, :, :2].max(1) / C).astype(int)
            for i in range(len(self.T)):
                for cx in range(lo[i, 0], hi[i, 0] + 1):
                    for cy in range(lo[i, 1], hi[i, 1] + 1):
                        self.cells.setdefault((cx, cy), []).append(i)

    def z(self, x, y, near):
        np = self.np
        ids = self.cells.get((int(math.floor(x / 32.0)), int(math.floor(y / 32.0))))
        if not ids:
            return None
        T = self.T[ids]
        A, B, Cc = T[:, 0], T[:, 1], T[:, 2]
        v0, v1 = B[:, :2] - A[:, :2], Cc[:, :2] - A[:, :2]
        v2 = np.array([x, y]) - A[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        with np.errstate(all='ignore'):
            u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
            v = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
            ok = (np.abs(den) > 1e-9) & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        if not ok.any():
            return None
        zs = A[ok, 2] + u[ok] * (B[ok, 2] - A[ok, 2]) + v[ok] * (Cc[ok, 2] - A[ok, 2])
        return float(zs[np.argmin(np.abs(zs - near))])


def from_obj(text, cur, required, ground=None, replace=False):
    """The editor's segments (see from_client) with the OBJ's lines: an object named like
    a segment replaces that segment's line (its kind, width and links stay); other objects
    become new road segments, linked to segment ends within 40 units; replace = segments
    the file lacks are dropped (not those the game program needs). Points are re-spaced
    like the game's and dropped onto the road. -> (segments, report)"""
    lines = parse_obj_lines(text)
    segs = to_client(cur, required)['segments']
    by = {s['name']: s for s in segs}
    rep = {'updated': [], 'added': [], 'dropped': [], 'ignored': []}

    def prep(P):
        P = resample(P)
        if ground is not None:
            P = [[x, y, (lambda z: z if z is not None else zz)(ground.z(x, y, zz))] for x, y, zz in P]
        return P
    seen = set()
    new = []
    for name, P in lines.items():
        if len(P) < 2:
            rep['ignored'].append(name)
            continue
        base = re.sub(r'\.\d{3}$', '', name.split()[0])           # Blender's duplicate suffix
        m = re.match(r'^(.*?)\.lane(\d+)$', base)
        sname, lane = (m.group(1), int(m.group(2)) - 1) if m else (base, 0)
        s = by.get(sname)
        if s is not None and lane < len(s['lanes']):
            old = s['lanes'][lane]['points']
            if len(P) == len(old) and all(math.dist(a, b) < 0.01 for a, b in zip(P, old)):
                seen.add(sname)          # exported and not edited: left exactly as it was
                continue
            pts = prep(P)
            if math.dist(pts[0], old[0]) + math.dist(pts[-1], old[-1]) > math.dist(pts[-1], old[0]) + math.dist(pts[0], old[-1]):
                pts.reverse()      # the edges came back the other way round
            s['lanes'][lane]['points'] = pts
            s['changed'] = True
            s['rebound'] = len(s['lanes']) == 1
            seen.add(sname)
            rep['updated'].append(sname)
        else:
            new.append((name, prep(P)))
    if replace:
        keep = [s for s in segs if s['name'] in seen or s['required']]
        rep['dropped'] = [s['name'] for s in segs if s not in keep]
        gone = set(rep['dropped'])
        for s in keep:
            s['next'] = [n for n in s['next'] if n not in gone]
        segs = keep
    top = max([_num(s['name']) for s in segs] + [0])
    for name, P in new:
        top += 1
        sname = f'ShTrackNode{top}'
        s = {'name': sname, 'type': 1, 'civil': 0, 'enemy': 0, 'width': 12.0, 'next': [], 'changed': True,
             'lanes': [{'name': '', 'points': P}], 'required': False}
        for o in segs:
            oe, os_ = o['lanes'][0]['points'][-1], o['lanes'][0]['points'][0]
            if math.dist(oe, P[0]) < 40:
                o['next'].append(sname)
            if math.dist(os_, P[-1]) < 40:
                s['next'].append(o['name'])
        segs.append(s)
        rep['added'].append(f'{name} -> {sname}')
    return segs, rep
