"""Per-level draw distance (1x-5x) and sky dome rotation, patched into the built disc.

Draw distance works like the debug mod's FAR VIEW (debugmod.py), with this level's factor:
the level's cull radius (ShLevel+0x12e4c), the camera's fog range (vkCamera +0xad8/+0xadc,
setFogRange) and far clip (+0xabc, setNearFar). The values the game uses are kept as the
base; when the game changes them they are taken as the new base and multiplied again.
It runs at the start of every ShLevel::draw (its first two instructions jump to the cave).
The sky dome: ShLevel::draw builds its matrix at the camera with vkMatrix::makeXYZ
(0x156f9c); the cave's SKYXYZ calls it, then turns the dome about Z and scales it with the
draw distance (so the far scenery stays inside it).

With the debug mod on as well, its R3 + Up toggle doubles this factor (the debug mod then
only toggles; this code does the work) - see debugmod.patch(external_dd=True).
Single player only (2-player keeps the game's values).

Cave: ShPauseLevelState::addMenu, a debug-menu builder the release game never calls."""
import math
import struct

from . import hitpoints
from .mips import Asm, hi_lo

CAVE, CAVE_SIZE = 0x1b07a8, 1164
LEVEL_CODES = ['TEST', 'PG1', 'GE1', 'VE1', 'KW1', 'FR1', 'PAN1', 'PG2', 'EN2', 'GE2', 'PAN2', 'FR2', 'KW2', 'VE2', 'MID']
DRAW = 0x156d38
DRAW_ORIG = (0x27bdfee0, 0xffbf0100)            # addiu sp,sp,-0x120 ; sd ra,0x100(sp)
SKY_CALL, MAKE_XYZ = 0x156f9c, 0x271260
SET_FOG_RANGE, SET_NEAR_FAR = 0x2a0820, 0x2894b0
GGAME = 0x356258
MAX_DIST = 5.0

# data (at label 'data')
CURF, APPLIED, APP_F, LASTLV, B_CULL, A_CULL, B_FMIN, B_FMAX, A_FMIN, A_FMAX, B_FAR, A_FAR = range(0, 48, 4)
TAB = 48                                         # 15 x (factor, cos, sin)


def _w(elf, va):
    return struct.unpack_from('<I', elf, hitpoints.v2o(elf, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def _factor(a, dd_on, tag):
    """f0 = this level's factor (x2 when the debug mod's FAR VIEW is on), 1 in 2-player;
    t6 = its table row. Uses t3-t7."""
    a.lui('t3', hi_lo(GGAME)[0])
    a.lw('t3', hi_lo(GGAME)[1], 't3')
    a.li('t7', 'data')
    a.addiu('t7', 't7', TAB)
    a.addiu('t6', 't7', 12 * 15)                 # row 15 (x1, no turn) until the level is known
    a.lif('f0', 1.0)
    a.lw('t4', 0x10, 't3')
    a.andi('t4', 't4', 0xf00)
    a.bne('t4', 'zero', tag)
    a.lw('t4', 0xb24, 't3')
    a.sltiu('t5', 't4', 15)
    a.beq('t5', 'zero', tag)
    a.sll('t5', 't4', 3)
    a.sll('t4', 't4', 2)
    a.addu('t5', 't5', 't4')
    a.addu('t6', 't7', 't5')
    a.lwc1('f0', 0, 't6')
    if dd_on:
        a.li('t7', dd_on)
        a.lw('t7', 0, 't7')
        a.beq('t7', 'zero', tag)
        a.nop()
        a.add_s('f0', 'f0', 'f0')
    a.label(tag)


def _build(dd_on=None):
    a = Asm(CAVE)
    # ---- the start of ShLevel::draw (a0 = the level)
    a.label('draw')
    a.addiu('sp', 'sp', -0x70)
    a.sd('ra', 0x60, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 'a3', 's0', 's1', 's2')):
        a.sd(r, 8 * i, 'sp')
    a.swc1('f12', 0x40, 'sp')
    a.swc1('f13', 0x44, 'sp')
    a.swc1('f14', 0x48, 'sp')
    a.swc1('f15', 0x4c, 'sp')
    a.move('s0', 'a0')
    a.li('s1', 'data')
    a.lw('t0', LASTLV, 's1')                     # a new level: nothing applied to it yet
    a.beq('t0', 's0', 'same')
    a.nop()
    a.sw('zero', APPLIED, 's1')
    a.sw('s0', LASTLV, 's1')
    a.label('same')
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.lw('t1', 0x2304, 't0')                     # the player
    a.beq('t1', 'zero', 'out')
    a.nop()
    a.lw('t1', 0xc48, 't1')                      # its ShCamera
    a.beq('t1', 'zero', 'out')
    a.nop()
    a.lw('s2', 0x1d0, 't1')                      # its vkCamera
    a.beq('s2', 'zero', 'out')
    a.nop()
    _factor(a, dd_on, 'f_draw')
    a.swc1('f0', CURF, 's1')
    a.lif('f1', 1.0)
    a.c_eq_s('f0', 'f1')
    a.bc1f('apply')
    a.nop()
    a.lw('t2', APPLIED, 's1')                    # x1: put the game's values back if changed
    a.beq('t2', 'zero', 'out')
    a.nop()
    a.jal('restore')
    a.nop()
    a.b('out')
    a.nop()
    a.label('apply')
    a.lw('t2', APPLIED, 's1')
    a.beq('t2', 'zero', 'cull')
    a.lwc1('f1', APP_F, 's1')
    a.c_eq_s('f0', 'f1')                         # the factor changed: from the base again
    a.bc1t('cull')
    a.nop()
    a.jal('restore')
    a.nop()
    a.label('cull')
    a.lw('t2', APPLIED, 's1')
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.lwc1('f2', 0x2e4c, 't0')
    a.beq('t2', 'zero', 'cullnew')
    a.lwc1('f1', A_CULL, 's1')
    a.c_eq_s('f2', 'f1')
    a.bc1t('fog')
    a.nop()
    a.label('cullnew')
    a.swc1('f2', B_CULL, 's1')
    a.lwc1('f0', CURF, 's1')
    a.mul_s('f2', 'f2', 'f0')
    a.swc1('f2', A_CULL, 's1')
    a.swc1('f2', 0x2e4c, 't0')
    a.label('fog')
    a.lw('t2', APPLIED, 's1')
    a.lwc1('f2', 0xad8, 's2')
    a.lwc1('f3', 0xadc, 's2')
    a.beq('t2', 'zero', 'fognew')
    a.lwc1('f1', A_FMIN, 's1')
    a.c_eq_s('f2', 'f1')
    a.bc1f('fognew')
    a.lwc1('f1', A_FMAX, 's1')
    a.c_eq_s('f3', 'f1')
    a.bc1t('far')
    a.nop()
    a.label('fognew')
    a.swc1('f2', B_FMIN, 's1')
    a.swc1('f3', B_FMAX, 's1')
    a.lwc1('f0', CURF, 's1')
    a.mul_s('f12', 'f2', 'f0')
    a.mul_s('f13', 'f3', 'f0')
    a.swc1('f12', A_FMIN, 's1')
    a.swc1('f13', A_FMAX, 's1')
    a.jal(SET_FOG_RANGE)
    a.move('a0', 's2')
    a.label('far')
    a.lw('t2', APPLIED, 's1')
    a.lwc1('f2', 0xabc, 's2')
    a.beq('t2', 'zero', 'farnew')
    a.lwc1('f1', A_FAR, 's1')
    a.c_eq_s('f2', 'f1')
    a.bc1t('applied')
    a.nop()
    a.label('farnew')
    a.swc1('f2', B_FAR, 's1')
    a.lwc1('f0', CURF, 's1')
    a.mul_s('f13', 'f2', 'f0')
    a.swc1('f13', A_FAR, 's1')
    a.lwc1('f12', 0xab8, 's2')
    a.lwc1('f14', 0xac0, 's2')
    a.jal(SET_NEAR_FAR)
    a.move('a0', 's2')
    a.label('applied')
    a.addiu('t2', 'zero', 1)
    a.sw('t2', APPLIED, 's1')
    a.lwc1('f0', CURF, 's1')
    a.swc1('f0', APP_F, 's1')
    a.label('out')
    a.ld('ra', 0x60, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 'a3', 's0', 's1', 's2')):
        a.ld(r, 8 * i, 'sp')
    a.lwc1('f12', 0x40, 'sp')
    a.lwc1('f13', 0x44, 'sp')
    a.lwc1('f14', 0x48, 'sp')
    a.lwc1('f15', 0x4c, 'sp')
    a.addiu('sp', 'sp', 0x70)
    a.word(DRAW_ORIG[0])
    a.j(DRAW + 8)
    a.word(DRAW_ORIG[1])

    # ---- restore (s0 = level, s1 = data, s2 = vkCamera): the game's values back
    a.label('restore')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.sw('zero', APPLIED, 's1')
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.lwc1('f0', B_CULL, 's1')
    a.swc1('f0', 0x2e4c, 't0')
    a.lwc1('f12', B_FMIN, 's1')
    a.lwc1('f13', B_FMAX, 's1')
    a.jal(SET_FOG_RANGE)
    a.move('a0', 's2')
    a.lwc1('f12', 0xab8, 's2')
    a.lwc1('f13', B_FAR, 's1')
    a.lwc1('f14', 0xac0, 's2')
    a.jal(SET_NEAR_FAR)
    a.move('a0', 's2')
    a.ld('ra', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x10)

    # ---- the sky dome's matrix: at the camera, turned about Z, scaled with the draw distance
    a.label('skyxyz')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0, 'sp')
    a.sd('s0', 0x10, 'sp')
    a.jal(MAKE_XYZ)
    a.move('s0', 'a0')
    _factor(a, dd_on, 'f_sky')
    a.lwc1('f1', 4, 't6')                        # cos
    a.lwc1('f2', 8, 't6')                        # sin
    a.mul_s('f1', 'f1', 'f0')
    a.mul_s('f2', 'f2', 'f0')
    a.swc1('f1', 0x00, 's0')
    a.swc1('f2', 0x04, 's0')
    a.neg_s('f3', 'f2')
    a.swc1('f3', 0x10, 's0')
    a.swc1('f1', 0x14, 's0')
    a.swc1('f0', 0x28, 's0')
    a.ld('ra', 0, 'sp')
    a.ld('s0', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)
    while a.pc % 16:
        a.nop()
    a.label('data')
    code = a.assemble()
    return code, dict(a.labels)


def normalize(levels):
    out = {}
    for c, v in (levels or {}).items():
        if c not in LEVEL_CODES or not isinstance(v, dict):
            continue
        d = max(1.0, min(MAX_DIST, float(v.get('dist') or 1)))
        r = int(round(float(v.get('sky_rot') or 0))) % 360
        if d != 1.0 or r:
            out[c] = {'dist': round(d, 2), 'sky_rot': r}
    return out


def patch(elf, orig, levels, dd_on=None):
    """levels: {code: {'dist': 1..5, 'sky_rot': 0..359}}; dd_on: the debug mod's FAR VIEW
    flag address when the debug mod is built too. The program unchanged when nothing is set
    (and no debug mod needs it)."""
    levels = normalize(levels)
    if not levels:
        return elf
    assert (_w(orig, DRAW), _w(orig, DRAW + 4)) == DRAW_ORIG, 'unexpected program (ShLevel::draw)'
    assert _w(orig, SKY_CALL) == 0x0C000000 | (MAKE_XYZ >> 2), 'unexpected program (sky dome call)'
    code, L = _build(dd_on)
    data = bytearray(TAB + 12 * 16)
    struct.pack_into('<3f', data, TAB + 12 * 15, 1.0, 1.0, 0.0)
    for lid, c in enumerate(LEVEL_CODES):
        v = levels.get(c, {'dist': 1.0, 'sky_rot': 0})
        t = math.radians(v['sky_rot'])
        struct.pack_into('<3f', data, TAB + 12 * lid, v['dist'], math.cos(t), math.sin(t))
    blob = code + bytes(data)
    assert len(blob) <= CAVE_SIZE, f'leveldraw cave too small: {len(blob)}'
    b = bytearray(elf)
    o = hitpoints.v2o(b, CAVE)
    b[o:o + len(blob)] = blob
    _put(b, DRAW, 0x08000000 | (L['draw'] >> 2))
    _put(b, DRAW + 4, 0)
    _put(b, SKY_CALL, 0x0C000000 | (L['skyxyz'] >> 2))
    return bytes(b)
