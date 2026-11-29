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
