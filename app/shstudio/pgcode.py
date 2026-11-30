"""World positions the Proving Grounds levels keep in the game program, for level resize.

ShProvingGrounds (PG1) and ShProvingGrounds2 (PG2) place targets, barrel lines, a grid of
ground probes, a waypoint and the turbo-jump take-off point at numbers written into the
code (lui/ori float constants), and drop them onto the road with a ray: when the ray finds
no road the game prints "no hit in pg targets" and quits to the PS2 menu. When one of these
levels is resized, the same constants are scaled (about the world origin) so everything
still lands on the road.

Which constants are positions (found by rule, the same rule for both classes):
* every argument of placeBarrels (x1, y1, x2, y2 of a barrel line)
* ShTargetTrigger arguments f12 (trigger range), f14 and f15 (side offsets); f13 is a
  fraction of a driving line's length and scales with the line by itself
* the probe grid start (-76.5, 316) and its row/column steps, the start distance 6111 of
  the target run and its step 5, the waypoint offsets (preTrans) and radius
* advance() distance in initStartPositions, and the jump point (235, -88.7, -3.5) in update
* the drop ray: start height 2 (setXYZ z) and length 4, in initEntities and placeBarrels
"""
import re
import struct

LEVEL_CLASS = {'PG1': '16ShProvingGrounds', 'PG2': '17ShProvingGrounds2'}

LUI_AT = 0x3C010000
ORI_AT = 0x34210000


def _symbols(elf):
    shoff = struct.unpack_from('<I', elf, 0x20)[0]
    shn, shstr = struct.unpack_from('<HH', elf, 0x30)
    secs = [struct.unpack_from('<10I', elf, shoff + 40 * i) for i in range(shn)]
    so = secs[shstr][4]

    def nm(off, base):
        return elf[base + off:elf.index(b'\0', base + off)].decode('latin1')
    by = {nm(s[0], so): s for s in secs}
    sym, strt = by['.symtab'], by['.strtab']
    funcs = {}
    for k in range(sym[5] // 16):
        n, val, size, info, _o, _sh = struct.unpack_from('<IIIBBH', elf, sym[4] + 16 * k)
        if info & 0xf == 2 and size:
            funcs[nm(n, strt[4])] = (val, size)
    text = [s for s in secs if s[3] and s[2] & 4]
    return funcs, text


def _v2o(text, v):
    for s in text:
        if s[3] <= v < s[3] + s[5]:
            return s[4] + v - s[3]
    raise ValueError(hex(v))


def _f(bits):
    return struct.unpack('<f', struct.pack('<I', bits))[0]


def _consts(elf, text, va, size):
    """[(index, lui_off, ori_off|None, fpu_reg, value)] plus the decoded words."""
    o0 = _v2o(text, va)
    W = list(struct.unpack_from(f'<{size // 4}I', elf, o0))
    out = []
    for i, w in enumerate(W):
        if w & 0xFFFF0000 != LUI_AT:
            continue
        hi, lo, j, ori = w & 0xFFFF, 0, i + 1, None
        if j < len(W) and W[j] & 0xFFFF0000 == ORI_AT:
            lo, ori, j = W[j] & 0xFFFF, o0 + 4 * j, j + 1
        reg = None
        for k in range(j, min(j + 3, len(W))):
            if W[k] & 0xFFFF07FF == 0x44810000:          # mtc1 $at, $fN
                reg = (W[k] >> 11) & 31
                break
        if reg is not None:
            out.append((i, o0 + 4 * i, ori, reg, _f(hi << 16 | lo)))
    return out, W, o0


def _next_call(W, i, funcs_by_addr, span=14):
    for k in range(i, min(i + span, len(W))):
        if W[k] >> 26 == 3:
            return funcs_by_addr.get((W[k] & 0x3FFFFFF) << 2, '')
    return ''


def sites(elf, cls):
    """File offsets (lui, ori|None, value) of the position constants of one class."""
    funcs, text = _symbols(elf)
    by_addr = {v[0]: n for n, v in funcs.items()}
    picked = []

    def fn(name):
        return funcs.get(f'{name}__{cls}') or next((v for n, v in funcs.items() if n.startswith(f'{name}__{cls}')), None)

    # initEntities
    va, size = fn('initEntities')
    cs, W, _ = _consts(elf, text, va, size)
    for i, lui, ori, reg, v in cs:
        call = _next_call(W, i, by_addr)
        take = False
        if call.startswith('placeBarrels__'):
            take = True
        elif call.startswith('__15ShTargetTrigger') and 'vkLineSpline' in call and reg in (12, 14, 15):
            take = True
        elif call.startswith('preTrans__') or call.startswith('__17ShWaypointTrigger'):
            take = reg in (12, 13)
        elif reg in (20, 21) and round(v, 3) in (-76.5, 316.0, 6111.0, -11.0):
            take = True
        else:
            # a step added to / subtracted from the probe grid or target-run counters
            # (the first float op on it must be that add/sub: a multiplier of a line length
            # goes through mul.s first and is left alone)
            for k in range(i + 2, min(i + 9, len(W))):
                w = W[k]
                if w >> 26 == 0x11 and (w >> 21) & 31 == 16:          # COP1 single op
                    fd, fs_, ft = (w >> 6) & 31, (w >> 11) & 31, (w >> 16) & 31
                    if w & 0x3F in (0, 1) and fd == fs_ and fd in (20, 21) and ft == reg:
                        take = True
                    if reg in (fs_, ft):
                        break
        if take:
            picked.append((lui, ori, v))
    # the drop-to-road ray (initEntities and placeBarrels): start height (setXYZ z) and
    # length, so it still spans the doubled ground heights
    for name in ('initEntities', 'placeBarrels'):
        va, size = fn(name)
        cs, W, _ = _consts(elf, text, va, size)
        for i, lui, ori, reg, v in cs:
            call = _next_call(W, i, by_addr, 9)
            if (call.startswith('setXYZ__') and reg == 14) or (call.startswith('addRay__') and v > 0):
                picked.append((lui, ori, v))
    # initStartPositions: distance advanced along the start line
    va, size = fn('initStartPositions')
    cs, W, _ = _consts(elf, text, va, size)
    for i, lui, ori, reg, v in cs:
        if _next_call(W, i, by_addr, 6).startswith('advance__'):
            picked.append((lui, ori, v))
    # update: the turbo-jump take-off point
    va, size = fn('update')
    cs, W, _ = _consts(elf, text, va, size)
    for i, lui, ori, reg, v in cs:
        if round(v, 2) in (235.0, -88.7, -3.5):
            picked.append((lui, ori, v))
    return picked


def scale(elf, cls, f, orig):
    """Multiply the class's position constants by f (pivot = world origin). The places
    are found in the shipped program `orig` (the rules look at the shipped values)."""
    b = bytearray(elf)
    n = 0
    for lui, ori, _v in sites(orig, cls):
        hi = struct.unpack_from('<I', b, lui)[0] & 0xFFFF
        lo = struct.unpack_from('<I', b, ori)[0] & 0xFFFF if ori else 0
        nv = struct.unpack('<I', struct.pack('<f', _f(hi << 16 | lo) * f))[0]
        if ori:
            struct.pack_into('<I', b, lui, LUI_AT | nv >> 16)
            struct.pack_into('<I', b, ori, ORI_AT | nv & 0xFFFF)
        else:                                   # only the top half fits: round to it
            struct.pack_into('<I', b, lui, LUI_AT | min(0xFFFF, (nv + 0x8000) >> 16))
        n += 1
    return bytes(b), n


def restore(elf, orig, cls):
    """Put the class's constants back to the shipped values (level revert)."""
    b = bytearray(elf)
    for lui, ori, _v in sites(orig, cls):
        b[lui:lui + 4] = orig[lui:lui + 4]
        if ori:
            b[ori:ori + 4] = orig[ori:ori + 4]
    return bytes(b)


# ---------------------------------------------------------------- traffic list (NPC.TXT)
# A placed AI vehicle only appears if the level's traffic manager has one of its type in
# its pool, and the pool is filled from the level's NPC list (ShLevel::initEntities ->
# ShLoadLevel::readLevelNPC -> ShTrafficManager::loadBot -> ShBotBank::load ->
# ShBot::Create). Every level's constructor copies 'cdrom0:\\XX\\NPC.TXT' into the level
# (+0x12884) - except the Proving Grounds, which set no name, so they never get traffic.
# npc_patch makes their constructor copy 'cdrom0:\\PGn\\NPC.TXT' too: the cdrom branch's
# closing jump goes to the first host0 block (only used when running from a PC), which
# now holds the 20-byte copy and then jumps on; the string goes over the dead host0
# '../rom/.../PFX.TXT' path. (In two-player mode the game looks for MPNPC.TXT instead.)
NPC_FIELD = 0x2884            # off the level + 0x10000 base the constructor keeps in $v1


def _npc_sites(elf, cls, need_str=True):
    funcs, text = _symbols(elf)
    va, size = funcs[f'__{cls}']
    o0 = _v2o(text, va)
    W = list(struct.unpack_from(f'<{size // 4}I', elf, o0))
    # the two path-mode tests: beqz $v0, <../rom block>; beqz $v0, <host0:PGn block>
    tg = [va + 4 * k + 4 + ((w & 0xFFFF) - (0x10000 if w & 0x8000 else 0)) * 4
          for k, w in enumerate(W) if w & 0xFFFF0000 == 0x10400000]
    if len(tg) < 2:
        raise ValueError('constructor layout not recognised')
    rom_block, host_block = tg[0], tg[1]
    bk = (host_block - 8 - va) // 4               # the cdrom branch's closing 'b'
    w = W[bk]
    if w >> 16 != 0x1000:
        raise ValueError('constructor layout not recognised (no closing branch)')
    end = host_block - 8 + 4 + ((w & 0xFFFF) - (0x10000 if w & 0x8000 else 0)) * 4
    # the dead '../rom/.../PFX' string the rom block loads
    s_addr = None
    for k in range((rom_block - va) // 4, len(W) - 1):
        a, b = W[k], W[k + 1]
        if a >> 26 == 0xF and b >> 26 == 9 and (b >> 21) & 31 == (a >> 16) & 31:
            addr = ((a & 0xFFFF) << 16) + ((b & 0xFFFF) - (0x10000 if b & 0x8000 else 0))
            try:
                so = _v2o_any(elf, addr)
            except ValueError:
                continue
            s = elf[so:elf.index(b'\0', so)]
            if s.startswith(b'host0:../') and re.search(rb'PFX\d?\.TXT$', s.upper()) and len(s) >= 20 and addr % 4 == 0:
                s_addr = addr
                break
    if s_addr is None and need_str:
        raise ValueError('no spare string found')
    return {'branch': o0 + 4 * bk, 'block': o0 + (host_block - va), 'block_va': host_block,
            'end_va': end, 'str_va': s_addr, 'str': _v2o_any(elf, s_addr) if s_addr else None}


def _v2o_any(elf, v):
    shoff = struct.unpack_from('<I', elf, 0x20)[0]
    shn = struct.unpack_from('<H', elf, 0x30)[0]
    for i in range(shn):
        s = struct.unpack_from('<10I', elf, shoff + 40 * i)
        if s[3] and s[1] != 8 and s[3] <= v < s[3] + s[5]:
            return s[4] + v - s[3]
    raise ValueError(hex(v))


def npc_patched(elf, cls):
    st = _npc_sites(elf, cls, need_str=False)
    return struct.unpack_from('<I', elf, st['branch'])[0] == 0x10000001


def npc_patch(elf, code):
    """Make a Proving Grounds level read cdrom0:\\<code>\\NPC.TXT. Returns the new program."""
    cls = LEVEL_CLASS[code]
    if npc_patched(elf, cls):
        return elf
    st = _npc_sites(elf, cls)
    name = ('cdrom0:\\' + code + '\\NPC.TXT').encode() + b'\0'
    assert len(name) == 20
    b = bytearray(elf)
    b[st['str']:st['str'] + 20] = name
    S = st['str_va']
    hi, lo = (S + 0x8000) >> 16 & 0xFFFF, S & 0xFFFF
    A3, A0, A1, A2, V1 = 7, 4, 5, 6, 3

    def i_type(op, rs, rt, imm):
        return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)
    f = NPC_FIELD
    words = [
        i_type(0x0F, 0, A3, hi),                  # lui   a3, hi(str)
        i_type(0x09, A3, A3, lo),                 # addiu a3, a3, lo(str)
        i_type(0x1A, A3, A0, 7), i_type(0x1B, A3, A0, 0),       # ldl/ldr a0, 0(a3)
        i_type(0x1A, A3, A1, 15), i_type(0x1B, A3, A1, 8),      # ldl/ldr a1, 8(a3)
        i_type(0x23, A3, A2, 16),                 # lw    a2, 16(a3)
        i_type(0x2C, V1, A0, f + 7), i_type(0x2D, V1, A0, f),   # sdl/sdr a0, +0(v1)
        i_type(0x2C, V1, A1, f + 15), i_type(0x2D, V1, A1, f + 8),
        i_type(0x2B, V1, A2, f + 16),             # sw    a2, +16(v1)
    ]
    pc = st['block_va'] + 4 * len(words)
    words.append(0x10000000 | (((st['end_va'] - (pc + 4)) >> 2) & 0xFFFF))   # b end
    words.append(0x3C020001)                      # lui v0, 1   (the original delay slot)
    for k, w in enumerate(words):
        struct.pack_into('<I', b, st['block'] + 4 * k, w)
    struct.pack_into('<I', b, st['branch'], 0x10000001)        # b <block> (its delay slot stays)
    return bytes(b)


def npc_restore(elf, orig, code):
    cls = LEVEL_CLASS[code]
    st = _npc_sites(orig, cls)
    b = bytearray(elf)
    for o, n in ((st['branch'], 4), (st['block'], 14 * 4), (st['str'], 20)):
        b[o:o + n] = orig[o:o + n]
    return bytes(b)


# ---------------------------------------------------------------- drop-point check
# initEntities probes a grid and placeBarrels lays barrel lines, each point dropped onto
# the road with a ray from height 2 down 4 units (x the level's scale). A point with no
# collision in that span makes the game print "no hit in pg targets" and quit to the PS2
# menu - e.g. after road geometry under it was moved away.
def _const(elf, lui, ori):
    hi = struct.unpack_from('<I', elf, lui)[0] & 0xFFFF
    lo = struct.unpack_from('<I', elf, ori)[0] & 0xFFFF if ori else 0
    return _f(hi << 16 | lo)


def drop_points(elf, code):
    """[(kind, x, y)] the level's code drops onto the road, plus the ray (top z, length).
    Values come from the program as it is now (so a resized level gives resized points)."""
    import math
    cls = LEVEL_CLASS[code]
    funcs, text = _symbols(elf)
    by_addr = {v[0]: n for n, v in funcs.items()}
    va, size = funcs[f'initEntities__{cls}']
    cs, W, _ = _consts(elf, text, va, size)
    vals = [(i, reg, _const(elf, lui, ori)) for i, lui, ori, reg, _v in cs]
    pts = []
    # barrel lines: the four arguments of each placeBarrels call, grouped by that call
    calls = {}
    for i, reg, v in vals:
        j = next((k for k in range(i, len(W)) if W[k] >> 26 == 3), None)
        if j is None or not by_addr.get((W[j] & 0x3FFFFFF) << 2, '').startswith('placeBarrels__'):
            continue
        if reg in (12, 13, 14, 15):
            calls.setdefault(j, {})[reg] = v
    for j in sorted(calls):
        a = calls[j]
        if len(a) == 4:
            x1, y1, x2, y2 = a[12], a[13], a[14], a[15]
            n = max(1, int(math.hypot(x2 - x1, y2 - y1) / 3))
            pts += [('barrel', x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n) for k in range(n + 1)]
    # the probe grid (start, column step, row step: the constants the rules in sites() pick)
    orig = sites(elf, cls)
    by_off = {lui: (lui, ori) for lui, ori, _v in orig}
    grid = {}
    for i, lui, ori, reg, v0 in cs:
        if lui in by_off and reg in (20, 21, 0):
            grid.setdefault(reg, []).append(_const(elf, lui, ori))
    z0, length = 2.0, 4.0
    for i, lui, ori, reg, v0 in cs:
        call = _next_call(W, i, by_addr, 9)
        if call.startswith('setXYZ__') and reg == 14:
            z0 = _const(elf, lui, ori)
        elif call.startswith('addRay__') and _const(elf, lui, ori) > 0:
            length = _const(elf, lui, ori)
    try:
        y0, x0 = grid[21][0], grid[20][0]
        steps = [abs(v) for v in grid.get(0, [])]
        cstep, rstep = sorted(steps)[:2] if len(steps) >= 2 else (1.465 * z0 / 2, 42.8 * z0 / 2)
        for r in range(10):
            for c in range(13):
                pts.append(('target', x0 - cstep * c, y0 - rstep * r))
    except (KeyError, IndexError):
        pass
    return pts, z0, length


def check_drops(level_pck, elf, code):
    """{'total', 'hit', 'missed': [(kind, x, y)]} for a level archive's collision."""
    import numpy as np
    from . import trackfile as TF, vkstream
    pts, z0, length = drop_points(elf, code)
    pcs, _ = vkstream.split(level_pck)
    p = next(p for p in pcs if p.cls == 'vkTrack')
    t = TF.Track.parse(p.body[p.data_off:])
    tris = []
    for g in t.groups:
        for m in g.meshes:
            if not m.collide:
                continue
            P = m.v['p'].astype(np.float64)
            k = 0
            for ln in m.lens:
                for j in range(ln - 2):
                    tris.append(P[k + j:k + j + 3])
                k += ln
    T = np.array(tris) if tris else np.zeros((0, 3, 3))
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    lo, hi = T[:, :, :2].min(1), T[:, :, :2].max(1)
    missed = []
    for kind, x, y in pts:
        sel = np.where((lo[:, 0] <= x) & (hi[:, 0] >= x) & (lo[:, 1] <= y) & (hi[:, 1] >= y))[0]
        ok = False
        for s in sel:
            v0, v1 = c[s, :2] - a[s, :2], b[s, :2] - a[s, :2]
            v2 = np.array([x, y]) - a[s, :2]
            den = v0[0] * v1[1] - v1[0] * v0[1]
            if abs(den) < 1e-12:
                continue
            u = (v2[0] * v1[1] - v1[0] * v2[1]) / den
            v = (v0[0] * v2[1] - v2[0] * v0[1]) / den
            if u >= -1e-6 and v >= -1e-6 and u + v <= 1 + 1e-6:
                z = a[s, 2] + u * (c[s, 2] - a[s, 2]) + v * (b[s, 2] - a[s, 2])
                if z0 - length <= z <= z0:
                    ok = True
                    break
        if not ok:
            missed.append((kind, x, y))
    return {'total': len(pts), 'hit': len(pts) - len(missed), 'missed': missed}


# ---------------------------------------------------------------- skip instead of quit
# When a drop ray finds no road the code prints "no hit in pg targets" and calls exit().
# nohit_patch turns each of those exit() calls into a jump to "next item" of its loop,
# so a target / barrel with no road under it is just left out and the level still loads
# (moved road geometry no longer sends the game to the PS2 menu). Where every drop hits,
# nothing changes.
def _nohit_sites(elf, code):
    """[(file offset of 'jal exit', branch target va, its va)] for both functions."""
    cls = LEVEL_CLASS[code]
    funcs, text = _symbols(elf)
    exit_va = funcs['exit'][0]
    jal_exit = 0x0C000000 | (exit_va >> 2)
    out = []
    for name in (f'initEntities__{cls}', next(n for n in funcs if n.startswith(f'placeBarrels__{cls}'))):
        va, size = funcs[name]
        o0 = _v2o(text, va)
        W = list(struct.unpack_from(f'<{size // 4}I', elf, o0))
        orig_w = W
        for k, w in enumerate(orig_w):
            if w != jal_exit and not (w >> 26 == 4 and k > 0 and orig_w[k - 1] == 0):
                pass
            if w != jal_exit:
                continue
            cont = None
            for j in range(k + 1, len(W)):
                x = W[j]
                # add.s / sub.s $f20, $f20, $f0 (the loop's step) right after a branch
                if x >> 26 == 0x11 and (x >> 21) & 31 == 16 and x & 0x3F in (0, 1) \
                        and (x >> 6) & 31 == 20 and (x >> 11) & 31 == 20 and (x >> 16) & 31 == 0:
                    if j >= 1 and W[j - 1] >> 26 == 0x11 and W[j - 1] & 0x3F == 2:       # mul.s f0 first
                        cont = j - 1
                    elif j >= 6 and W[j - 6] & 0xFFFF0000 == LUI_AT:                    # lui/ori/mtc1 ... bnez; sub.s
                        cont = j - 6
                    break
            if cont is not None:
                out.append((o0 + 4 * k, va + 4 * cont, va + 4 * k))
    return out


def nohit_patched(elf, code):
    """True when neither function calls exit() any more (the shipped program has one call
    in each)."""
    cls = LEVEL_CLASS[code]
    funcs, text = _symbols(elf)
    jal_exit = 0x0C000000 | (funcs['exit'][0] >> 2)
    for name in (f'initEntities__{cls}', next(n for n in funcs if n.startswith(f'placeBarrels__{cls}'))):
        va, size = funcs[name]
        W = struct.unpack_from(f'<{size // 4}I', elf, _v2o(text, va))
        if jal_exit in W:
            return False
    return True


def nohit_patch(elf, code):
    b = bytearray(elf)
    n = 0
    for off, target, va in _nohit_sites(elf, code):
        struct.pack_into('<I', b, off, 0x10000000 | (((target - (va + 4)) >> 2) & 0xFFFF))   # b <next item>
        n += 1
    return bytes(b), n


def nohit_restore(elf, orig, code):
    b = bytearray(elf)
    for off, _t, _v in _nohit_sites(orig, code):
        b[off:off + 4] = orig[off:off + 4]
    return bytes(b)
