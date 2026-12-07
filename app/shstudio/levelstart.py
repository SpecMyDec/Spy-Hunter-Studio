"""Mission time limit and the weapons selected at the start, per level.
(research/levelstart.md: static RE of SLUS_200.56.)

Time limit: ShLevel+0x12e08 (float seconds), stored by each level class's constructor; the
load screen (ShGame::getLevelTimes) and the mission-select cards (ShMSetupState::levelTimes)
show their own copies. The patch rewrites getLevelTimes as a lookup in a 15-float table (by
level index 0..14 = gGame+0xb24), makes levelTimes jump to it, and a hook in
ShLevel::initPlayers (0x153dd0, before ShPlayer::init) writes the table value into the level.

Starting weapon: ShPlayer+0xd68 = offensive index (0 gun, 1 missile, 2 EMP, 3 rail),
+0xd70 = defensive index (0 oil, 1 smoke, 2 flame). ShPlayer::init's `sw zero,0xd68(s3)`
(0x1bb5f4) becomes a jal to code in the room levelTimes leaves (0x195e28) that picks the
level's byte from a table next to the times; a slot the level does not have (-1) is skipped,
so the game falls back to gun / oil. The HUD's copies (ShHUD +0x364/+0x368) are updated.
After the bike, a respawn or a van docking the game goes back to oil as it always does.
"""
import struct

from . import hitpoints
from .mips import Asm, hi_lo

LEVEL_CODES = ['TEST', 'PG1', 'GE1', 'VE1', 'KW1', 'FR1', 'PAN1', 'PG2', 'EN2', 'GE2', 'PAN2', 'FR2', 'KW2', 'VE2', 'MID']
DEFAULT_TIMES = [480, 480, 420, 360, 420, 420, 420, 420, 420, 420, 360, 360, 360, 300, 540]
MISSION_TIME = 420                 # level 0 with the custom-level patch is built as Key West
TIME_MIN, TIME_MAX = 30, 5999
OFFENSIVE = ['Machine gun', 'Missiles', 'EMP', 'Rail gun']
DEFENSIVE = ['Oil slick', 'Smoke screen', 'Flame thrower']

GLT, GLT_SIZE = 0x130898, 156      # ShGame::getLevelTimes
TAB = 0x1308c0                     # 15 floats
SEL = 0x130900                     # 15 bytes: low nibble offensive, high nibble defensive
LT, LT_SIZE = 0x195e20, 156        # ShMSetupState::levelTimes -> j GLT; its body is WSEL's room
WSEL = 0x195e28
TIMEHOOK, TIMEHOOK_SIZE = 0x1b5810, 112      # ShReviewLevelState::addMenu (dead debug builder)
TIME_SITE, TIME_ORIG = 0x153dd0, 0x3c150035  # lui s5,0x35 in ShLevel::initPlayers
WSEL_SITE, WSEL_ORIG = 0x1bb5f4, 0xae600d68  # sw zero,0xd68(s3) in ShPlayer::init


def _word(b, va):
    return struct.unpack_from('<I', b, hitpoints.v2o(b, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def defaults(mission_on):
    t = list(DEFAULT_TIMES)
    if mission_on:
        t[0] = MISSION_TIME
    return t


def normalize(times, weapons):
    """times {code: seconds}, weapons {code: [off, def]} -> cleaned (defaults dropped)."""
    t, w = {}, {}
    for c, v in (times or {}).items():
        if c in LEVEL_CODES and v is not None:
            t[c] = max(TIME_MIN, min(TIME_MAX, int(round(float(v)))))
    for c, v in (weapons or {}).items():
        if c in LEVEL_CODES and v:
            o, d = max(0, min(3, int(v[0] or 0))), max(0, min(2, int(v[1] or 0)))
            if o or d:
                w[c] = [o, d]
    return t, w


def _glt(times):
    a = Asm(GLT)
    a.sltiu('v0', 'a1', 15)
    a.beq('v0', 'zero', 'zero_')
    a.sll('v1', 'a1', 2)
    hi, lo = hi_lo(TAB)
    a.lui('v0', hi)
    a.addu('v0', 'v0', 'v1')
    a.jr('ra')
    a.lwc1('f0', lo, 'v0')
    a.label('zero_')
    a.jr('ra')
    a.mtc1('zero', 'f0')
    code = a.assemble()
    assert len(code) <= TAB - GLT
    return code + bytes(TAB - GLT - len(code)) + b''.join(struct.pack('<f', float(v)) for v in times)


def _timehook():
    a = Asm(TIMEHOOK)
    a.lui('s5', 0x35)                       # the replaced instruction
    a.lw('t1', 0x61ec, 's5')                # gAllLevels (debug): keep its 1000 s
    a.bne('t1', 'zero', 'done')
    a.lw('t0', 0x6258, 's5')                # gGame
    a.lw('t0', 0xb24, 't0')                 # level index 0..14
    a.sltiu('t1', 't0', 15)
    a.beq('t1', 'zero', 'done')
    a.sll('t0', 't0', 2)
    hi, lo = hi_lo(TAB)
    a.lui('t1', hi)
    a.addu('t1', 't1', 't0')
    a.lw('t1', lo, 't1')
    a.beq('t1', 'zero', 'done')             # 0.0 = keep the class's value
    a.lui('t2', 1)
    a.addu('t2', 's4', 't2')                # s4 = the level
    a.sw('t1', 0x2e08, 't2')
    a.label('done')
    a.jr('ra')
    a.nop()
    code = a.assemble()
    assert len(code) <= TIMEHOOK_SIZE
    return code


def _wsel():
    a = Asm(WSEL)
    a.sw('zero', 0xd68, 's3')               # the replaced store (the game's default: gun)
    a.lui('t0', 0x35)
    a.lw('t1', 0x6258, 't0')
    a.lw('t1', 0xb24, 't1')
    a.sltiu('t2', 't1', 15)
    a.beq('t2', 'zero', 'ret')
    a.nop()
    hi, lo = hi_lo(SEL)
    a.lui('t2', hi)
    a.addu('t2', 't2', 't1')
    a.lbu('t2', lo, 't2')
    a.lw('t0', 0x625c, 't0')                # gLevel
    a.lui('t3', 1)
    a.addu('t0', 't0', 't3')                # gLevel + 0x10000
    a.andi('t1', 't2', 3)
    a.sll('t3', 't1', 2)
    a.addu('t3', 't0', 't3')
    a.lw('t3', 0x3a10, 't3')                # that offensive slot's weapon (-1 = none)
    a.addiu('t3', 't3', 1)
    a.beq('t3', 'zero', 'def')
    a.srl('t2', 't2', 4)
    a.sw('t1', 0xd68, 's3')
    a.label('def')
    a.andi('t2', 't2', 3)
    a.sll('t3', 't2', 2)
    a.addu('t3', 't0', 't3')
    a.lw('t3', 0x3a20, 't3')                # that defensive slot (-1 = none)
    a.addiu('t3', 't3', 1)
    a.beq('t3', 'zero', 'hud')
    a.nop()
    a.sw('t2', 0xd70, 's3')
    a.label('hud')
    a.lw('t0', 0xdf0, 's3')                 # the HUD's copies (its pippers)
    a.lw('t1', 0xd68, 's3')
    a.lw('t2', 0xd70, 's3')
    a.sw('t1', 0x364, 't0')
    a.jr('ra')
    a.sw('t2', 0x368, 't0')
    a.label('ret')
    a.jr('ra')
    a.nop()
    code = a.assemble()
    assert len(code) <= LT + LT_SIZE - WSEL, len(code)
    return code


def _jal(t):
    return (3 << 26) | ((t >> 2) & 0x3ffffff)


def check(orig):
    if _word(orig, TIME_SITE) != TIME_ORIG or _word(orig, WSEL_SITE) != WSEL_ORIG:
        raise ValueError('level start: unexpected words at the hook sites')


def patch(elf, orig, times, weapons, mission_on=False):
    """elf with the time limits / starting weapons ({code: seconds}, {code: [off, def]})."""
    times, weapons = normalize(times, weapons)
    if not times and not weapons:
        return elf
    check(orig)
    b = bytearray(elf)
    tab = defaults(mission_on)
    for c, v in times.items():
        tab[LEVEL_CODES.index(c)] = v
    blob = bytearray(_glt(tab))
    sel = bytearray(15)
    for c, (o, d) in weapons.items():
        sel[LEVEL_CODES.index(c)] = o | (d << 4)
    blob += bytes(SEL - (GLT + len(blob)))
    blob += sel
    assert GLT + len(blob) <= GLT + GLT_SIZE, len(blob)
    o = hitpoints.v2o(b, GLT)
    b[o:o + len(blob)] = blob
    a = Asm(LT)
    a.j(GLT)
    a.nop()
    lt = a.assemble()
    o = hitpoints.v2o(b, LT)
    b[o:o + len(lt)] = lt
    th = _timehook()
    o = hitpoints.v2o(b, TIMEHOOK)
    b[o:o + len(th)] = th
    _put(b, TIME_SITE, _jal(TIMEHOOK))
    if weapons:
        ws = _wsel()
        o = hitpoints.v2o(b, WSEL)
        b[o:o + len(ws)] = ws
        _put(b, WSEL_SITE, _jal(WSEL))
    return bytes(b)
