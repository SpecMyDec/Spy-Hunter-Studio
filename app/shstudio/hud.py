"""HUD layout (1 player): where the two console pods, their pieces, the time / speed
readouts, the message bar, WRONG WAY and the rear-view mirror sit on screen.
(research/hud.md: static RE of SLUS_200.56, every site checked against the game's words.)

How the game does it. ShHUD's constructor writes the anchors for DRAW_CONFIG 0 (full
screen) in one block (0x134b40..0x134ba0): left pod target (-25, 20) and slide start
(-125, 20), right pod (415, 20) / (515, 20), mirror x 200, shown y 0, hidden y -100 (ints
and floats). Every console sprite is placed at its pod anchor + an addiu immediate; the
ones that slide in are placed twice (constructConsole and the slide in updateConsole).
Text (vk2dText) uses absolute immediates, x from the left and y UP from the bottom of the
640 x 448 screen; sprites use x from the left, y DOWN, top-left corner.

The patch (built from settings['hud'] at ISO build time): the anchor block rewritten in
place (same length, keeps its branch to the shared tail), and every piece's immediates
moved by its offset. No code cave."""
import struct

from . import hitpoints

SCREEN = (640, 448)
LIMIT = 600                                  # largest offset either way

# ---------------------------------------------------------------- the anchor block
BLOCK = 0x134b40
BLOCK_WORDS = 25
BLOCK_TAIL = 0x134c5c                        # b to the tail shared with the 2-player layouts
STOCK = {'MX': 200, 'MY': 0, 'MH': -100, 'LX': -25, 'LY': 20, 'RX': 415, 'RY': 20}
SLIDE = 100                                  # the pods slide in from 100 px off their place

V0, V1, AT, S0, ZERO, A2 = 2, 3, 1, 16, 0, 6


def _addiu(rt, rs, i):
    return 0x24000000 | rs << 21 | rt << 16 | (i & 0xffff)


def _sw(rt, off, base=S0):
    return 0xAC000000 | base << 21 | rt << 16 | (off & 0xffff)


def _lui(rt, i):
    return 0x3C000000 | rt << 16 | (i & 0xffff)


def _b(frm, to):
    return 0x10000000 | (((to - frm - 4) >> 2) & 0xffff)


def _f32hi(n):
    u = struct.unpack('<I', struct.pack('<f', float(n)))[0]
    if u & 0xffff:
        raise ValueError(f'{n} is not a lui-only float')
    return u >> 16


def lui_float(n):
    """The nearest value to n a float with a zero low half can hold (any integer up to
    256, even ones up to 512, multiples of 4 up to 1024...)."""
    n = int(round(n))
    step = 1
    while abs(n) > 256 * step:
        step *= 2
    return int(round(n / step) * step)


def block_words(MX, MY, MH, LX, LY, RX, RY):
    """The constructor's full-screen anchor block; stock values give the game's own fields
    (the game's instructions are in a different order, so not its exact words)."""
    LX0, RX0 = LX - SLIDE, RX + SLIDE      # equal slides: the slide ends when the LEFT pod lands
    ws = [_addiu(V0, ZERO, MX), _sw(V0, 0xe0), _sw(V0, 0xe8),
          _addiu(V1, ZERO, MY), _sw(V1, 0xe4),
          _addiu(V1, ZERO, MH), _sw(V1, 0xec),
          _lui(AT, _f32hi(MX)), _sw(AT, 0xf0),
          _lui(AT, _f32hi(MH)), _sw(AT, 0xf4),
          _addiu(V0, ZERO, LX), _sw(V0, 0x0c),
          _addiu(V0, ZERO, LX0), _sw(V0, 0x1c),
          _addiu(V0, ZERO, LY), _sw(V0, 0x10), _sw(V0, 0x20),
          _addiu(V0, ZERO, RX), _sw(V0, 0x14),
          _addiu(V0, ZERO, RX0),
          _addiu(V1, ZERO, RY), _sw(V1, 0x18),
          None,                              # b tail (it stores v1 = RY into +0x28)
          _sw(V0, 0x24)]                     # delay slot
    i = ws.index(None)
    ws[i] = _b(BLOCK + 4 * i, BLOCK_TAIL)
    assert len(ws) == BLOCK_WORDS
    return ws


# the game's own block: these words must be there before it is replaced
BLOCK_ORIG_CHECK = {0x134b40: 200, 0x134b50: -100, 0x134b70: -25, 0x134b78: 20, 0x134b80: 415,
                    0x134b8c: -125, 0x134b98: 515}

# ---------------------------------------------------------------- pieces
# sites: (vaddr, stock immediate, axis) - axis 'x' / 'y' (sprite, y down) or 'ty' (text,
# y up: moves the other way). All are addiu rt, rs, imm except the TIME_X special.
TIME_X = 0x137898                            # move a2,zero (time text x = 0) -> addiu a2,zero,x
TIME_X_ORIG = 0x0000302d


def _xy(x, y, vx, vy, both=None):
    s = [(x, vx, 'x'), (y, vy, 'y')]
    if both:                                 # the slide's copy in updateConsole
        s += [(both[0], vx, 'x'), (both[1], vy, 'y')]
    return s


_OFF_ICONS = [0x13b034, 0x13b0e4, 0x13b1a0, 0x13b254, 0x13b354, 0x13b404, 0x13b4c0, 0x13b574]
_DEF_ICONS = [0x13bbec, 0x13bca0, 0x13bd54]

PIECES = [
    # key, label, pod ('left' / 'right' / None), sites, box (x, y, w, h) in the stock layout
    {'key': 'health', 'label': 'Health (car)', 'pod': 'left',
     'sites': _xy(0x1392e0, 0x1392e8, 114, -25, (0x1383cc, 0x1383d4)) + _xy(0x139cd8, 0x139ce0, 148, 7)
     + _xy(0x139e40, 0x139e44, 180, 40)},
    {'key': 'defensive', 'label': 'Defensive ammo', 'pod': 'left',
     'sites': _xy(0x139448, 0x139450, 68, 42, (0x1383fc, 0x138404)) + _xy(0x13bac4, 0x13bacc, 68, 42)
     + [s for a in _DEF_ICONS for s in _xy(a, a + 8, 98, 73)]},
    {'key': 'time', 'label': 'Mission time', 'pod': 'left',
     'sites': _xy(0x139394, 0x13939c, 23, 11, (0x1383e4, 0x1383ec)) + _xy(0x139514, 0x13951c, 108, 54)
     + [(TIME_X, 0, 'tx'), (0x1378a0, 383, 'ty'), (0x1378c8, 40, 'tx'), (0x1378d0, 368, 'ty')]},
    {'key': 'turbo', 'label': 'Turbo', 'pod': 'right',
     'sites': _xy(0x139968, 0x139970, 14, -24, (0x138414, 0x13841c)) + _xy(0x139c20, 0x139c28, 62, 25)
     + _xy(0x139dc8, 0x139dcc, 77, 41)},
    {'key': 'offensive', 'label': 'Weapon ammo', 'pod': 'right',
     'sites': _xy(0x139b00, 0x139b08, 60, 41, (0x138444, 0x13844c)) + _xy(0x13af2c, 0x13af34, 61, 44)
     + [s for a in _OFF_ICONS for s in _xy(a, a + 8, 92, 74)]},
    {'key': 'speed', 'label': 'Speed', 'pod': 'right',
     'sites': _xy(0x139a1c, 0x139a24, 104, 11, (0x13842c, 0x138434)) + _xy(0x139bcc, 0x139bd4, 108, 54)
     + [(0x137918, 543, 'tx'), (0x137920, 383, 'ty'), (0x13793c, 575, 'tx'), (0x137944, 368, 'ty')]},
    {'key': 'message', 'label': 'Message bar', 'pod': None,
     'sites': [(0x13a154, 60, 'tx'), (0x13a15c, 380, 'y'), (0x13a1d0, 59, 'tx'), (0x13a1d8, 380, 'y'),
               (0x1374e0, 320, 'tx'), (0x137678, 45, 'ty')]},
    {'key': 'wrongway', 'label': 'WRONG WAY', 'pod': None,
     'sites': [(0x13a2dc, 60, 'tx'), (0x13a2e4, 350, 'y'), (0x13a358, 59, 'tx'), (0x13a360, 350, 'y'),
               (0x137448, 239, 'tx'), (0x13744c, 75, 'ty')]},
]
BY_KEY = {p['key']: p for p in PIECES}
GROUPS = ['left', 'right', 'mirror']        # moved through the anchor block
KEYS = GROUPS + [p['key'] for p in PIECES]


SCALE_MIN, SCALE_MAX = 0.25, 4.0


def normalize(d):
    """{key: [dx, dy] or [dx, dy, sx, sy, rot]} without defaults; raises ValueError on bad
    keys/values. sx/sy = scale (0.25-4), rot = degrees clockwise (-180..180); the mirror
    can only move (its 3D picture is a fixed rectangle)."""
    out = {}
    for k, v in (d or {}).items():
        if k not in KEYS:
            raise ValueError(f'unknown HUD piece {k}')
        dx, dy = (int(round(float(v[0]))), int(round(float(v[1]))))
        dx, dy = max(-LIMIT, min(LIMIT, dx)), max(-LIMIT, min(LIMIT, dy))
        sx = sy = 1.0
        rot = 0.0
        if len(v) >= 5 and k != 'mirror':
            sx = max(SCALE_MIN, min(SCALE_MAX, round(float(v[2]), 3)))
            sy = max(SCALE_MIN, min(SCALE_MAX, round(float(v[3]), 3)))
            rot = round(((float(v[4]) + 180) % 360) - 180, 1)
        if k == 'mirror':
            dx = lui_float(STOCK['MX'] + dx) - STOCK['MX']
            dy = max(dy, STOCK['MH'] + 10 - STOCK['MY'])   # stays below its hidden place
        if sx != 1 or sy != 1 or rot:
            out[k] = [dx, dy, sx, sy, rot]
        elif dx or dy:
            out[k] = [dx, dy]
    return out


def _xf(v):
    return (v[2], v[3], v[4]) if len(v) >= 5 else (1.0, 1.0, 0.0)


# sizes of the HUD pictures (for the pieces' centres, the pivots of scale / rotate)
SIZES = {'HUD_skin_top.rgba': (256, 128), 'HUD_skin_bottom.rgba': (256, 32), 'HUD_damage_back.rgba': (128, 128),
         'HUD_time_spd_back.rgba': (128, 64), 'weapon_20.rgba': (128, 128), 'HUD_time.rgba': (32, 16),
         'HUD_car.rgba': (32, 64), 'weapon_ammo_smoke.rgba': (64, 64), 'HUD_turbo_back.rgba': (128, 128),
         'HUD_spd.rgba': (32, 16), 'speed_back_arrow.rgba': (32, 32), 'weapon_ammo_9mm.rgba': (64, 64),
         'HUD_rearview_back.rgba': (256, 128), 'HUD_rearview_skin.rgba': (256, 128)}
POD_PIVOT = (128, 80)                      # centre of a pod's frame, from its anchor
BAR_PIVOT = {'message': (314, 395), 'wrongway': (314, 365)}


def piece_centre(key):
    """Centre of a pod piece's pictures, relative to its pod's anchor (stock layout)."""
    xs, ys = [], []
    for _pod, piece, name, x, y, _f in PREVIEW:
        if piece == key:
            w, h = SIZES[name]
            xs += [x, x + w]
            ys += [y, y + h]
    return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)


def _m(p, sx, sy, rot):
    """2x3 affine: scale then rotate (clockwise on screen, y down) about point p."""
    import math
    c, s_ = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    a, b_, d, e = c * sx, -s_ * sy, s_ * sx, c * sy
    return (a, b_, p[0] - a * p[0] - b_ * p[1], d, e, p[1] - d * p[0] - e * p[1])


def _mul(m, n):
    """m after n."""
    a, b_, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b_ * D, a * B + b_ * E, a * C + b_ * F + c, d * A + e * D, d * B + e * E, d * C + e * F + f)


def slots_for(layout, squeeze=1.0, edges=None):
    """The 2D patch's per-slot transforms (hud2d.SLOTS) for the scaled / rotated pieces, in
    the raw 640-space the game draws in (pods already at their squeezed places): {slot:
    (a, b, c, d, e, f, text sx, text sy, strip)}; {} when nothing is scaled or rotated."""
    lay = normalize(layout)
    if not any(len(v) >= 5 for v in lay.values()):
        return {}
    raw = _squeezed(lay, squeeze, normalize_edges(edges)) if squeeze < 1 else lay
    z = [0, 0]
    anchor = {'left': (STOCK['LX'] + raw.get('left', z)[0], STOCK['LY'] + raw.get('left', z)[1]),
              'right': (STOCK['RX'] + raw.get('right', z)[0], STOCK['RY'] + raw.get('right', z)[1])}
    pod_m, pod_s, pod_r = {}, {}, {}
    for pod in ('left', 'right'):
        sx, sy, rot = _xf(lay.get(pod, z))
        pv = (anchor[pod][0] + POD_PIVOT[0], anchor[pod][1] + POD_PIVOT[1])
        pod_m[pod], pod_s[pod], pod_r[pod] = _m(pv, sx, sy, rot), (sx, sy), rot
    out = {}

    def put(slot, m, ts, rot):
        if m != (1, 0, 0, 0, 1, 0) or ts != (1, 1):
            out[slot] = tuple(m) + (abs(ts[0]), abs(ts[1]), 1 if abs(rot) > 0.05 else 0)
    put('lpod', pod_m['left'], pod_s['left'], pod_r['left'])
    put('rpod', pod_m['right'], pod_s['right'], pod_r['right'])
    for p in PIECES:
        k = p['key']
        sx, sy, rot = _xf(lay.get(k, z))
        d = raw.get(k, z)
        if p['pod']:
            cx, cy = piece_centre(k)
            pv = (anchor[p['pod']][0] + cx + d[0], anchor[p['pod']][1] + cy + d[1])
            m = _mul(pod_m[p['pod']], _m(pv, sx, sy, rot))
            ts = (pod_s[p['pod']][0] * sx, pod_s[p['pod']][1] * sy)
            put(k, m, ts, rot + pod_r[p['pod']])
        else:
            pv = (BAR_PIVOT[k][0] + d[0], BAR_PIVOT[k][1] + d[1])
            put(k, _m(pv, sx, sy, rot), (sx, sy), rot)
    return out


def _word(b, va):
    return struct.unpack_from('<I', b, hitpoints.v2o(b, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def _imm(w):
    v = w & 0xffff
    return v - 0x10000 if v & 0x8000 else v


def check(orig):
    """The game's words at every site (raises if this is not the program the sites are for)."""
    for va, v in BLOCK_ORIG_CHECK.items():
        w = _word(orig, va)
        if w >> 26 != 9 or _imm(w) != v:
            raise ValueError(f'HUD layout: unexpected word at {va:#x}')
    for p in PIECES:
        for va, v, _ax in p['sites']:
            w = _word(orig, va)
            if va == TIME_X:
                ok = w == TIME_X_ORIG
            else:
                ok = w >> 26 == 9 and _imm(w) == v
            if not ok:
                raise ValueError(f'HUD layout: unexpected word at {va:#x} ({p["key"]})')


SKIN_W = 256                                 # HUD_skin_top.rgba: the pods' frame width


EDGES = ('left', 'centre', 'right')         # what a piece keeps its distance to on a wider screen
EDGE_KEYS = ['left', 'right', 'mirror', 'health', 'defensive', 'time', 'turbo', 'offensive', 'speed', 'message', 'wrongway']


def normalize_edges(d):
    """{key: 'left' / 'centre' / 'right'}; a key left out is Auto (the edge, or the centre,
    nearest the piece on the 4:3 screen)."""
    out = {}
    for k, v in (d or {}).items():
        if k not in EDGE_KEYS:
            raise ValueError(f'unknown HUD piece {k}')
        if v in EDGES:
            out[k] = v
        elif v not in (None, '', 'auto'):
            raise ValueError(f'unknown HUD anchor {v}')
    return out


def _box_centre_x(key, lay):
    """x of a piece's (or a pod's / the mirror's) middle on the 4:3 screen, and the pod
    scale its own offset is multiplied by."""
    z = [0, 0]
    if key in ('left', 'right'):
        return STOCK['LX' if key == 'left' else 'RX'] + lay.get(key, z)[0] + POD_PIVOT[0], 1.0
    if key == 'mirror':
        return STOCK['MX'] + lay.get('mirror', z)[0] + SKIN_W / 2, 1.0
    p = BY_KEY[key]
    d = lay.get(key, z)
    if not p['pod']:
        return BAR_PIVOT[key][0] + d[0], 1.0
    pod = p['pod']
    psx = _xf(lay.get(pod, z))[0]
    pivot = STOCK['LX' if pod == 'left' else 'RX'] + lay.get(pod, z)[0] + POD_PIVOT[0]
    return pivot + (piece_centre(key)[0] + d[0] - POD_PIVOT[0]) * psx, psx


def edge_of(key, lay, edges=None):
    """The anchor a piece uses: its own choice, else Auto (left / right third of the 4:3
    screen -> that edge, the middle third -> the centre)."""
    e = (edges or {}).get(key)
    if e in EDGES:
        return e
    c, _ = _box_centre_x(key, lay)
    return 'left' if c < SCREEN[0] / 3 else 'right' if c > SCREEN[0] * 2 / 3 else 'centre'


def _squeezed(lay, s, edges=None):
    """The layout in raw 640-space for a HUD the widescreen patch narrows by s about x = 320
    (widescreen.py), so it looks on the wide screen as designed on 4:3. Every piece keeps
    its distance from the edge it is anchored to (edge_of: left / right edge, or the
    centre), narrowed by s like everything else. Narrowing maps raw x to 320 + (x - 320) s,
    so a middle at 4:3 x = C goes to raw C + 320 - 320/s (left), C - 320 + 320/s (right) or
    C (centre), whatever the piece's size. Pod pieces ride on their pod, so a piece with
    another anchor than its pod's is moved by the difference (divided by the pod's scale,
    which its offset is multiplied by)."""
    z = [0, 0]
    k_ = 320 - 320 / s
    shift = {'left': k_, 'centre': 0.0, 'right': -k_}
    out = dict(lay)
    for g in ('left', 'right', 'mirror'):
        v = list(lay.get(g, z))
        v[0] = v[0] + round(shift[edge_of(g, lay, edges)])
        if g == 'mirror':
            v[0] = lui_float(STOCK['MX'] + v[0]) - STOCK['MX']
        if v[:2] != [0, 0] or len(v) > 2:
            out[g] = v
    for p in PIECES:
        k = p['key']
        want = shift[edge_of(k, lay, edges)]
        has = shift[edge_of(p['pod'], lay, edges)] if p['pod'] else 0.0
        if abs(want - has) < 0.5:
            continue
        _c, psx = _box_centre_x(k, lay)
        v = list(lay.get(k, z))
        v[0] = v[0] + round((want - has) / (psx or 1))
        out[k] = v
    return out


def patch(elf, orig, layout, squeeze=1.0, edges=None):
    """elf with the layout (settings['hud']) applied; elf itself when it is the stock one.
    squeeze < 1: the widescreen HUD (each piece kept to its edge, see _squeezed)."""
    lay = normalize(layout)
    if squeeze < 1:
        lay = _squeezed(lay, squeeze, normalize_edges(edges))
    if not lay:
        return elf
    check(orig)
    b = bytearray(elf)
    z = [0, 0]
    L, R, M = lay.get('left', z), lay.get('right', z), lay.get('mirror', z)
    if L != z or R != z or M != z:
        ws = block_words(STOCK['MX'] + M[0], STOCK['MY'] + M[1], STOCK['MH'],
                         STOCK['LX'] + L[0], STOCK['LY'] + L[1], STOCK['RX'] + R[0], STOCK['RY'] + R[1])
        for k, w in enumerate(ws):
            _put(b, BLOCK + 4 * k, w)
    for p in PIECES:
        d = lay.get(p['key'], z)
        pod = lay.get(p['pod'], z) if p['pod'] else z
        for va, v, ax in p['sites']:
            # sprites ride on their pod's anchor already; text is absolute, so it takes the
            # pod's move as well
            if ax == 'x':
                n = v + d[0]
            elif ax == 'y':
                n = v + d[1]
            elif ax == 'tx':
                n = v + d[0] + (pod[0] if p['pod'] else 0)
            else:                            # 'ty': text y counts up from the bottom
                n = v - d[1] - (pod[1] if p['pod'] else 0)
            if n == v:
                continue
            if not -0x8000 <= n < 0x8000:
                raise ValueError(f'HUD offset too big for {p["key"]}')
            if va == TIME_X:
                _put(b, va, _addiu(A2, ZERO, n))
            else:
                w = _word(orig, va)
                _put(b, va, (w & 0xffff0000) | (n & 0xffff))
    return bytes(b)


# ---------------------------------------------------------------- the preview
# The sprites the editor draws (texture name in the level archives, stock top-left, flip):
# pod-anchored ones are relative to their pod, the others absolute.
PREVIEW = [
    ('left', None, 'HUD_skin_top.rgba', 0, 0, False),
    ('left', None, 'HUD_skin_bottom.rgba', 0, 128, False),
    ('left', 'health', 'HUD_damage_back.rgba', 114, -25, False),
    ('left', 'time', 'HUD_time_spd_back.rgba', 23, 11, False),
    ('left', 'defensive', 'weapon_20.rgba', 68, 42, False),
    ('left', 'time', 'HUD_time.rgba', 108, 54, False),
    ('left', 'health', 'HUD_car.rgba', 148, 7, False),
    ('left', 'defensive', 'weapon_ammo_smoke.rgba', 98, 73, False),
    ('right', None, 'HUD_skin_top.rgba', 0, 0, True),
    ('right', None, 'HUD_skin_bottom.rgba', 0, 128, True),
    ('right', 'turbo', 'HUD_turbo_back.rgba', 14, -24, False),
    ('right', 'speed', 'HUD_time_spd_back.rgba', 104, 11, True),
    ('right', 'offensive', 'weapon_20.rgba', 60, 41, False),
    ('right', 'speed', 'HUD_spd.rgba', 108, 54, False),
    ('right', 'turbo', 'speed_back_arrow.rgba', 62, 25, False),
    ('right', 'offensive', 'weapon_ammo_9mm.rgba', 92, 74, False),
    ('mirror', None, 'HUD_rearview_back.rgba', 0, 0, False),
    ('mirror', None, 'HUD_rearview_skin.rgba', 0, 0, False),
]
# text the editor draws: (pod, piece, text, x, baseline from the top, size); measured on
# game screenshots (the game's font starts a little right of its x)
PREVIEW_TEXT = [
    ('left', 'time', '5:38', 0 + 22, 448 - 383, 24),
    ('left', 'time', 'MSN', 40 + 8, 448 - 368, 11),
    ('right', 'speed', '102', 543 + 8, 448 - 383, 24),
    ('right', 'speed', 'MPH', 575 + 8, 448 - 368, 11),
    (None, 'message', 'OBJECTIVE COMPLETE', 320, 448 - 45, 11),
    (None, 'wrongway', 'WRONG WAY', 239, 448 - 75, 13),
]
ANCHOR = {'left': (STOCK['LX'], STOCK['LY']), 'right': (STOCK['RX'], STOCK['RY']), 'mirror': (STOCK['MX'], STOCK['MY'])}
BAR = {'message': (60, 380), 'wrongway': (60, 350)}     # messagebar.rgb halves, absolute
