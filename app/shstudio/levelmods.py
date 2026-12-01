"""Per-level settings the game hard-codes: the music, the sky dome, the sun light and the
player's weapons. (research/music.md, sky_sun.md, weapons.md: static RE of SLUS_200.56.)

Music. Each level class has its own PlayMusic() that calls ShAudio::PlayMusic("mc3/x.mc3")
with the name loaded by lui a1 / addiu a1 (MUSIC_SITES). ShAudio::PlayMusic finds the name
in shMusicList (21 streams registered from AUDIO.MPK at start-up) and loops it. Choosing a
track = pointing that pair at another shMusicList name (MUSIC): only those 21 are streams.

Sky. The level constructor copies the sky model path into ShLevel+0x1262c with an inline
ldl/ldr copy of a fixed length (the shipped string + 1) from the address a lui/addiu pair
builds (SKY_SITES); loadEnvironment looks the basename up among the models loaded from the
level's XX.PCK (missing = crash), "" = no sky. Choosing another level's sky = its sky
objects (5-6 textures + the vkModel, path .../data/environments/...) in place of this
level's in XX.PCK and MPXX.PCK, and the pair pointed at a copy of the name in the cave
(one per level, so levels that share a string - PG1/PG2 ... - stay apart). The register the
lui writes is set again before any other use in every constructor (checked).

Sun. The first vkLight in XXD.PCK / MPXXD.PCK (the level's sun model): after its name 14
bytes of group header, then f32 direction xyz, ambient rgba, diffuse rgba, specular rgba
(edited in place). The world is prelit (vertex colours): the sun lights the cars, props and
targets, not the road and buildings.

Weapons. Every level constructor stores the player's weapon slots in ShLevel+0x10000+
0x39e0..0x3a30 (bike flags, ammo, then the slots gun, missile, EMP, rail, oil, smoke, flame,
tracker, scanner; -1 = not in this level); ShPlayer::init builds the weapon banks from them,
the vans refill the ammo. The patch: ShLevel::initPlayers (runs after the constructor and
before ShPlayer::init) calls the cave, which copies this level's row of WEAPON_TABLE over
those fields, skipping KEEP words (the game's value).

The cave: ShArtGui::addMenu (a debug-menu builder the release game never calls - no jal,
only its vtable entries, like the other caves the Studio uses)."""
import struct

from . import hitpoints
from .mips import Asm, hi_lo

LEVEL_CODES = ['PG1', 'GE1', 'VE1', 'KW1', 'FR1', 'PAN1', 'PG2', 'EN2', 'GE2', 'PAN2', 'FR2', 'KW2', 'VE2', 'MID']

CAVE, CAVE_SIZE = 0x1fbcc8, 7808
REGION = 0x800                       # this module's part of the cave (newslot.py has the rest)
TABLE = CAVE + 0x100                 # 14 rows x 21 words
ROW = 21 * 4
SKYSTR = CAVE + 0x600                # 14 x 32-byte names
KEEP = 0x7fffffff

HOOK, HOOK_WORD = 0x153dc8, 0x0080a02d          # ShLevel::initPlayers: move s4, a0

# ------------------------------------------------------------------ music
MUSIC = [  # (shMusicList name, its address)
    ('spyhunter - Theme', 0x3aa838), ('PG_Brass_1', 0x3aa858), ('build01', 0x3aa870), ('build02', 0x3aa880),
    ('build03', 0x3aa890), ('lose', 0x3aa8a0), ('win', 0x3aa8b0), ('gamewin', 0x3aa8c0),
    ('selection01', 0x3aa8d0), ('selection02', 0x3aa8e8), ('selection03', 0x3aa900),
    ('spyhunter - Double Agent', 0x3aa918), ('spyhunter - Eye Spy 16 sec stinger', 0x3aa940),
    ('spyhunter - Eye Spy 8 sec stinger', 0x3aa970), ('spyhunter - NY Trance', 0x3aa9a0),
    ('spyhunter - Road Kill', 0x3aa9c0), ('spyhunter - Rubber N Road', 0x3aa9e0), ('spyhunter - The Fuzz', 0x3aaa08),
    ('spyhunter - To The End', 0x3aaa28), ('Track_01', 0x3aaa48), ('Track_03', 0x3aaa60),
]
MUSIC_SITES = {   # lui a1, addiu a1, a1 in the level's PlayMusic
    'PG1': (0x1c913c, 0x1c9140), 'GE1': (0x13113c, 0x131144), 'VE1': (0x1ebc8c, 0x1ebc94),
    'KW1': (0x14e68c, 0x14e690), 'FR1': (0x12aa5c, 0x12aa60), 'PAN1': (0x19dd10, 0x19dd18),
    'PG2': (0x1cef94, 0x1cef98), 'EN2': (0x1231bc, 0x1231c4), 'GE2': (0x13262c, 0x132630),
    'PAN2': (0x1a0174, 0x1a0178), 'FR2': (0x12c43c, 0x12c444), 'KW2': (0x14fadc, 0x14fae0),
    'VE2': (0x1ed590, 0x1ed598), 'MID': (0x190134, 0x190138),
}

# ------------------------------------------------------------------ sky
SKIES = {  # sky model -> (a level holding it, label)
    'overcast_dawn.vk': ('PG1', 'Overcast dawn (Proving Grounds)'), 'germany_env.vk': ('GE1', 'Germany'),
    'france_dawn.vk': ('FR1', 'France dawn (France 1, Venice)'), 'stormy_env.vk': ('KW1', 'Stormy (Key West 1, England)'),
    'dusk.vk': ('PAN1', 'Dusk (Panama)'), 'france_day.vk': ('FR2', 'France day (France 2)'),
    'partly_cloudy.vk': ('KW2', 'Partly cloudy (Key West 2)'), 'mid_dusk.vk': ('MID', 'Desert dusk with moon (Mideast)'),
}
SKY_SITES = {   # lui, addiu (the copy's base), bytes the constructor copies
    'PG1': (0x1c8928, 0x1c892c, 30), 'PG2': (0x1ce76c, 0x1ce770, 30), 'GE1': (0x130a24, 0x130a28, 28),
    'GE2': (0x131ebc, 0x131ec0, 28), 'VE1': (0x1eb548, 0x1eb54c, 28), 'VE2': (0x1ecdd4, 0x1ecdd8, 28),
    'KW1': (0x14df34, 0x14df38, 27), 'FR1': (0x12a324, 0x12a328, 28), 'PAN1': (0x19d58c, 0x19d590, 21),
    'PAN2': (0x19fa04, 0x19fa08, 21), 'EN2': (0x1229bc, 0x1229c0, 27), 'FR2': (0x12bc64, 0x12bc68, 27),
    'KW2': (0x14f274, 0x14f278, 30), 'MID': (0x18f968, 0x18f96c, 25),
}
ENV_PATH = '/data/environments/'

# ------------------------------------------------------------------ weapons
SLOTS = [  # (key, field offset, label, [(id, name)])
    ('gun', 0x3a10, 'Machine gun', [(2, '9 mm'), (3, '15 mm'), (4, '25 mm')]),
    ('missile', 0x3a14, 'Missiles', [(6, 'Guided'), (7, 'Guided 2'), (9, 'Swarm')]),
    ('emp', 0x3a18, 'EMP', [(15, 'EMP gun'), (16, 'Guided EMP')]),
    ('rail', 0x3a1c, 'Rail gun', [(18, 'Rail gun')]),
    ('oil', 0x3a20, 'Oil slick', [(30, 'Oil slick')]),
    ('smoke', 0x3a24, 'Smoke screen', [(29, 'Smoke screen')]),
    ('flame', 0x3a28, 'Flamethrower', [(28, 'Flamethrower')]),
    ('tracker', 0x3a2c, 'Tracker', [(19, 'Tracker')]),
    ('scanner', 0x3a30, 'Scanner', [(20, 'Scanner')]),
]
AMMO = {'gun': 0x39ec, 'missile': 0x39f0, 'emp': 0x39f4, 'rail': 0x39f8, 'oil': 0x39fc, 'smoke': 0x3a00,
        'flame': 0x3a04, 'tracker': 0x3a08}
FIELD0 = 0x39e0
# the game's own loadout (the level constructors), slot order as SLOTS; -1 = none
VANILLA = {
    'PG1': (2, -1, -1, -1, 30, -1, -1, 19, -1), 'GE1': (2, 6, -1, -1, 30, -1, -1, 19, -1),
    'VE1': (2, 6, -1, -1, 30, -1, -1, 19, -1), 'KW1': (2, 7, -1, -1, 30, -1, -1, 19, -1),
    'FR1': (2, 7, -1, -1, 30, 29, -1, 19, -1), 'PAN1': (3, 7, -1, -1, 30, 29, -1, 19, -1),
    'PG2': (3, 7, 15, -1, 30, 29, -1, -1, 20), 'EN2': (3, 7, 15, -1, 30, 29, -1, -1, 20),
    'GE2': (3, 7, 15, -1, 30, 29, 28, -1, 20), 'PAN2': (4, 7, 15, -1, 30, 29, 28, -1, 20),
    'FR2': (4, 9, 15, -1, 30, 29, 28, -1, 20), 'KW2': (4, 9, 16, -1, 30, 29, 28, -1, 20),
    'VE2': (4, 9, 16, 18, 30, 29, 28, -1, 20), 'MID': (4, 9, 16, 18, 30, 29, 28, -1, 20),
}
# effects (PFX.TXT names, the count the shipped levels use) each weapon needs; an effect with
# a count loads <name>.vk from XXD.PCK
WEAPON_PFX = {
    2: [('muzzleFlash', 2), ('bullet', 10)], 3: [('muzzleGattle', 2), ('gallet', 50)], 4: [('muzzleGattle', 2), ('gallet', 50)],
    15: [('electroBall', 2), ('elecSplosion', 2), ('elezzle', 1), ('ringSplosion', 1)],
    16: [('electroBall', 2), ('elecSplosion', 2), ('elezzle', 1), ('ringSplosion', 1)],
    18: [('photon', 2), ('photoSplosion', 1), ('phozzle', 1), ('laserBurn', 4)],
    28: [('flameThrower', 1)], 29: [('smokeScreen', 2)], 30: [('oilSlick', 2)],
    19: [('tracker', 3), ('trackerHit', 2)],
}

# HUD pictures (textures in the level's XX.PCK, found by name when the HUD is built; each
# level only holds those of its own weapons)
WEAPON_HUD = {
    2: ['weapon_ammo_9mm.rgba'], 3: ['weapon_ammo_15mm.rgba'], 4: ['weapon_ammo_25mm.rgba'],
    6: ['weapon_ammo_unguidedmissle.rgba', 'ammo_reticle_unguided.rgba', 'ammo_reticle_guided.rgba'],
    7: ['weapon_ammo_guidedmissle.rgba', 'ammo_reticle_guided.rgba'],
    9: ['weapon_ammo_swarmmissle.rgba', 'ammo_reticle_guided.rgba'],
    15: ['weapon_ammo_emp.rgba', 'ammo_reticle_unguided_emp.rgba'],
    16: ['weapon_ammo_emp.rgba', 'ammo_reticle_guided_emp.rgba'],
    18: ['weapon_ammo_nrg.rgba', 'ammo_reticle_nrg.rgba'],
    28: [], 29: ['weapon_ammo_smoke.rgba'], 30: ['weapon_ammo_oil.rgba'],
    19: ['hud_tracker_reticule.rgba'], 20: ['hud_scanner.rgba', 'hud_scanner_back.rgba'],
}


def level_no(code):
    return LEVEL_CODES.index(code.upper()) + 1


def vanilla_ammo(code, slot, weapon=None):
    """The game's ammo for a weapon in this level - also the most its HUD dial (20
    segments) can show: gun 100 or 200 a segment, missiles 1 or 2 (swarm 4 or 8), the
    rest 1."""
    n = level_no(code)
    if slot == 'gun':
        return 2000 if n < 3 else 4000
    if slot == 'missile':
        return (20 if n < 8 else 40) * (4 if weapon == 9 else 1)
    return 20


def _w(elf, va):
    return struct.unpack_from('<I', elf, hitpoints.v2o(elf, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xFFFFFFFF)


def _pair_addr(elf, lui_va, addiu_va):
    hi, lo = _w(elf, lui_va) & 0xFFFF, _w(elf, addiu_va) & 0xFFFF
    return ((hi << 16) + (lo - 0x10000 if lo & 0x8000 else lo)) & 0xFFFFFFFF


def _set_pair(b, lui_va, addiu_va, addr):
    hi, lo = hi_lo(addr)
    _put(b, lui_va, (_w(b, lui_va) & 0xFFFF0000) | (hi & 0xFFFF))
    _put(b, addiu_va, (_w(b, addiu_va) & 0xFFFF0000) | (lo & 0xFFFF))


def _cstr(elf, va, n=64):
    o = hitpoints.v2o(elf, va)
    e = elf.index(b'\0', o, o + n)
    return elf[o:e].decode('latin1')


# ------------------------------------------------------------------ music
def music_get(elf, code):
    """Index into MUSIC of the level's track (None: not one of them)."""
    # the shipped levels load their own copy of the name ("mc3/build01.mc3"): compare text
    s = _cstr(elf, _pair_addr(elf, *MUSIC_SITES[code])).lower()
    return next((i for i, (n, v) in enumerate(MUSIC) if _cstr(elf, v).lower() == s), None)


def music_set(elf, orig, code, idx):
    """idx into MUSIC, or None = the game's own choice."""
    b = bytearray(elf)
    lui, add = MUSIC_SITES[code]
    if idx is None:
        for va in (lui, add):
            _put(b, va, _w(orig, va))
    else:
        _set_pair(b, lui, add, MUSIC[int(idx)][1])
    return bytes(b)


# ------------------------------------------------------------------ cave
def _code():
    a = Asm(CAVE)
    a.word(HOOK_WORD)                                    # move s4, a0 (the replaced instruction)
    a.lui('t0', 1)
    a.addu('t0', 'a0', 't0')                             # t0 = level + 0x10000
    a.lw('t1', 0x3a38, 't0')                             # level number 1..14
    a.addiu('t1', 't1', -1)
    a.word(0x2d2a000e)                                   # sltiu t2, t1, 14
    a.beq('t2', 'zero', 'done')
    a.nop()
    a.sll('t2', 't1', 2)                                 # row = TABLE + n * 84
    a.sll('t3', 't1', 4)
    a.sll('t4', 't1', 6)
    a.addu('t3', 't3', 't4')
    a.addu('t3', 't3', 't2')
    a.li('t4', TABLE)
    a.addu('t3', 't3', 't4')
    a.addiu('t5', 't0', FIELD0)
    a.addiu('t6', 'zero', 21)
    a.lui('t8', 0x7fff)
    a.ori('t8', 't8', 0xffff)                            # KEEP
    a.label('loop')
    a.lw('t7', 0, 't3')
    a.beq('t7', 't8', 'skip')
    a.nop()
    a.sw('t7', 0, 't5')
    a.label('skip')
    a.addiu('t3', 't3', 4)
    a.addiu('t6', 't6', -1)
    a.bne('t6', 'zero', 'loop')
    a.addiu('t5', 't5', 4)
    a.label('done')
    a.jr('ra')
    a.nop()
    code = a.assemble()
    assert len(code) <= TABLE - CAVE
    return code


def _rows(elf):
    """The current weapon rows (KEEP everywhere when the cave holds no table)."""
    if _w(elf, HOOK) != (0x0C000000 | (CAVE >> 2)):
        return [[KEEP] * 21 for _ in LEVEL_CODES]
    o = hitpoints.v2o(elf, TABLE)
    return [list(struct.unpack_from('<21I', elf, o + ROW * i)) for i in range(14)]


def _sky_names(elf):
    """Per level: the name in its cave slot when its sky pair points there, else None."""
    out = []
    for i, c in enumerate(LEVEL_CODES):
        l, a, n = SKY_SITES[c]
        out.append(_cstr(elf, SKYSTR + 32 * i, 32) if _pair_addr(elf, l, a) == SKYSTR + 32 * i else None)
    return out


def _write_cave(elf, orig, rows, skies):
    """Lay out the cave from the weapon rows and sky names; back to the original bytes
    (and hook) when nothing uses it."""
    b = bytearray(elf)
    o = hitpoints.v2o(b, CAVE)
    weapons_on = any(w != KEEP for r in rows for w in r)
    if not weapons_on and not any(s is not None for s in skies):
        b[o:o + REGION] = orig[o:o + REGION]
        _put(b, HOOK, _w(orig, HOOK))
        return bytes(b)
    cave = bytearray(REGION)
    code = _code()
    cave[:len(code)] = code
    for i, r in enumerate(rows):
        struct.pack_into('<21I', cave, 0x100 + ROW * i, *[w & 0xFFFFFFFF for w in r])
    for i, s in enumerate(skies):
        if s is not None:
            e = s.encode('latin1')[:31]
            cave[0x600 + 32 * i:0x600 + 32 * i + len(e)] = e
    b[o:o + REGION] = cave
    _put(b, HOOK, (0x0C000000 | (CAVE >> 2)) if weapons_on else _w(orig, HOOK))
    return bytes(b)


# ------------------------------------------------------------------ sky (program side)
def sky_get(elf, code):
    """The sky model name the level's constructor asks for ('' = none)."""
    l, a, n = SKY_SITES[code]
    return _cstr(elf, _pair_addr(elf, l, a), 64).replace('\\', '/').split('/')[-1]


def sky_set(elf, orig, code, name):
    """name: a sky model basename, '' = no sky, None = the game's own."""
    i = LEVEL_CODES.index(code)
    l, a, n = SKY_SITES[code]
    skies = _sky_names(elf)
    skies[i] = None if name is None else name
    b = bytearray(_write_cave(elf, orig, _rows(elf), skies))
    if name is None:
        for va in (l, a):
            _put(b, va, _w(orig, va))
    else:
        _set_pair(b, l, a, SKYSTR + 32 * i)
    return bytes(b)


# ------------------------------------------------------------------ weapons
def weapons_get(elf, code):
    """{slot key: weapon id (-1 none)}, {slot: ammo or None (the game's)} and whether the
    level has its own loadout."""
    row = _rows(elf)[LEVEL_CODES.index(code)]
    van = VANILLA[code]
    slots, ammo = {}, {}
    for k, (key, off, _l, _o) in enumerate(SLOTS):
        w = row[(off - FIELD0) // 4]
        slots[key] = van[k] if w == KEEP else (w if w < 0x80000000 else w - 0x100000000)
    for key, off in AMMO.items():
        w = row[(off - FIELD0) // 4]
        ammo[key] = None if w == KEEP else w * (4 if key == 'missile' and slots.get('missile') == 9 else 1)
    return slots, ammo, any(w != KEEP for w in row)


def weapons_check(slots):
    """A reason the loadout would hang the game, or None."""
    if slots.get('gun', -1) < 0:
        return 'The machine gun must stay: the weapon switch loops for ever without an offensive weapon.'
    if all(slots.get(k, -1) < 0 for k in ('oil', 'smoke', 'flame')):
        return 'Keep at least one of oil slick, smoke screen and flamethrower: the switch loops for ever without a defensive weapon.'
    for key, off, label, opts in SLOTS:
        v = slots.get(key, -1)
        if v >= 0 and v not in [i for i, _n in opts]:
            return f'{label}: weapon {v} does not belong in that slot'
    return None


def weapons_set(elf, orig, code, slots=None, ammo=None):
    """slots None = the game's own loadout (and ammo); else every slot given, ammo values
    or None per weapon (the game's)."""
    rows = _rows(elf)
    i = LEVEL_CODES.index(code)
    row = [KEEP] * 21
    if slots is not None:
        why = weapons_check(slots)
        if why:
            raise ValueError(why)
        for key, off, _l, _o in SLOTS:
            row[(off - FIELD0) // 4] = int(slots.get(key, -1)) & 0xFFFFFFFF
        for key, off in AMMO.items():
            v = (ammo or {}).get(key)
            if v is not None:
                # the HUD's ammo dial has 20 segments, sized for the game's own amount
                # (drawOffensive / drawDefensive): more ammo reads past it and crashes
                # swarm missiles: the game multiplies the field by 4 when it fills the bank
                per = 4 if key == 'missile' and int(slots.get(key, -1)) == 9 else 1
                top = vanilla_ammo(code, key, int(slots.get(key, -1)))
                row[(off - FIELD0) // 4] = max(1, min(top, int(v)) // per)
    rows[i] = row
    return _write_cave(elf, orig, rows, _sky_names(elf))


def restore_level(elf, orig, code):
    """Music, sky and weapons of one level back to the game's."""
    elf = music_set(elf, orig, code, None)
    elf = weapons_set(elf, orig, code, None)
    return sky_set(elf, orig, code, None)


# ------------------------------------------------------------------ sun (XXD.PCK)
_HDR = bytes.fromhex('0001000000001b10010000000000')


def sun_offset(dpck):
    """Where the sun's light record starts in a level's XXD.PCK (the first vkLight)."""
    i = dpck.find(b'vkLight\0')
    if i < 0:
        raise ValueError('no light in this archive')
    n = struct.unpack_from('<I', dpck, i + 16)[0]
    L = i + 20 + n
    if dpck[L:L + 14] != _HDR:
        raise ValueError('unexpected light layout')
    return L + 14


def sun_get(dpck):
    v = struct.unpack_from('<15f', dpck, sun_offset(dpck))
    r = lambda x: [round(float(t), 4) for t in x]   # noqa: E731
    return {'direction': r(v[0:3]), 'ambient': r(v[3:6]), 'diffuse': r(v[7:10]), 'specular': r(v[11:14])}


def sun_set(dpck, sun):
    """sun: any of direction (xyz, made unit length), ambient / diffuse / specular (rgb)."""
    import math
    b = bytearray(dpck)
    L = sun_offset(b)
    if 'direction' in sun:
        x, y, z = (float(t) for t in sun['direction'])
        n = math.sqrt(x * x + y * y + z * z) or 1.0
        struct.pack_into('<3f', b, L, x / n, y / n, z / n)
    for key, off in (('ambient', 12), ('diffuse', 28), ('specular', 44)):
        if key in sun:
            struct.pack_into('<3f', b, L + off, *[max(0.0, min(4.0, float(t))) for t in sun[key]])
    return bytes(b)
