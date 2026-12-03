"""A 15th mission: the game's unused level 0 ("TEST LEVEL") made a real mission slot.
(research/new_level_slot.md; static RE of SLUS_200.56, checked in PCSX2.)

Level 0 already has a row in every 15-entry level table and in the save data, and its file
names are '\\TEST\\TEST.PCK;1', TESTD.PCK, MPTEST.PCK, MPTESTD.PCK - so the mission lives in a
folder TEST on the disc (the ISO builder adds the folder). The patch:

* FACTORY (ShLoadLevelState::enter 0x1a73f4, 'beqz s1' = level 0 builds a Proving Grounds):
  a call to the cave; for level 0 it builds a ShKeyWestLevel (the least scripted class: no
  named road segments but ShTrackNode1, a base-only update), gives it the cave's copy of
  the class's vtable and points its file fields at TEST\\...: OBJECTS.TXT, TEST.AI,
  TEST.WTR, NPC.TXT, PFX.TXT. The archives inside are Key West 1's (the folder starts as a
  copy of KW1), so the paths inside them stay Key West's.
* OBJECTIVES (the vtable copy's objectiveComplete): the base class (targets 100..129), then
  a Waypoint/trigger Objective 0..9 completes objective 0..9 (0 = the primary). A Waypoint
  with Objective -1 ends the mission; it is a success when the primary objective is done.
* MENU (ShMenu1, single-player mission select): the ring 1..14 becomes 1..14, 0 (up, down,
  the card carousel in preUpdateSliders and drawStatus, updateStatus from 0); card 0 is a
  copy of card 14 with its own flip card (pictures) and its own texts; level 0 is always
  open; X on it starts the mission at once (the briefing menu, ShMenu5, has no card 0).
* getLevelName(0) (pause / review screens) returns the mission's name instead of
  "TEST TRACK".

* MORE CUSTOM LEVELS in the same slot: each has its own disc folder whose four letters are
  also its file stem (TEST: TEST.PCK...; T001: T001.PCK, MPT001.PCK, T001.AI...). On card 15,
  L1/R1 (or Left/Right) - ShMenu1's empty l1/r1/left/right vtable entries - pick the next or
  previous one: the cave rewrites 'TEST' in every level-0 path (the 8 archive paths in the
  program's tables and the 5 field paths here) with that level's letters, and copies its
  name, card texts and number into the live buffers and into card 0. They share level 0's
  save record and the slot's settings (music, weapons, objectives...). The first level's
  letters are written into the paths at build time.

The cave: the second half of ShArtGui::addMenu (levelmods.py uses the first 0x800 bytes)."""
import struct

from . import hitpoints, levelmods
from .mips import Asm

BASE = levelmods.CAVE + 0x800
SIZE = levelmods.CAVE_SIZE - 0x800
FOLDER = 'TEST'

MALLOC_ALIGN, MALLOC = 0x283348, 0x2833b0
KW_CTOR, KW_SIZE, KW_VT, VT_LEN = 0x14de70, 0x13a40, 0x3eac40, 208
LEVEL_OBJC, PLAYER_OBJC = 0x1575e0, 0x1c63d0
STRCPY, FLIPCARD = 0x304878, 0x16fc58
INSTANCE, CHANGE_STATE, VKGETTIME = 0x1975e8, 0x197648, 0x27ed18
IS_OPEN = 0x16f860
MID_PICS = (0x3fbfa0, 0x3fbfb8, 0x3fbfd0)        # new_menu/mid_scene1..3.rgb

FIELDS = [  # ShLevel field, the cdrom path the game opens
    (0x126f4, FOLDER + '\\TEST.AI'), (0x12adc, FOLDER + '\\TEST.WTR'), (0x1230c, FOLDER + '\\OBJECTS.TXT'),
    (0x12884, 'cdrom0:\\' + FOLDER + '\\NPC.TXT'), (0x1294c, 'cdrom0:\\' + FOLDER + '\\PFX.TXT'),
]
TEXTS = [  # (key, card offset, room incl. NUL, default)
    ('name1', 0x20, 30, 'NEW'), ('name2', 0x3e, 30, 'MISSION'), ('number', 0x98, 3, '15'),
    ('brief1', 0x9b, 100, 'A CUSTOM MISSION'), ('brief2', 0xff, 100, 'MADE WITH SATCOM.'),
    ('brief3', 0x163, 100, ''), ('brief4', 0x1c7, 100, ''), ('brief5', 0x22b, 97, ''),
]
NAME_ROOM = 40
HINT_CALLS = [0x1a8d00, 0x1a8d60]                    # jal getNextLevel before the 9-line tables
# level 0's archive paths in the program's file tables ('\\TEST\\TEST.PCK;1', 'TEST/TEST.PCK'...)
ELF_PATHS = [0x3cda98, 0x3cdba0, 0x3cdca8, 0x3cdd98, 0x3cde88, 0x3cdff0, 0x3ce158, 0x3ce248]
SEL_LEVEL = 0x37405c                                 # ShMenu1's selected level
PLAY_MOVE = 0x19d2d8                                 # ShMSetupState::playSoundMove
VT_SITES = {0x3fe8c4: 0x16f790, 0x3fe8cc: 0x16f798, 0x3fe8e4: 0x16fa30, 0x3fe8ec: 0x16fa38}  # r1 l1 left right
VT_DIR = {0x3fe8c4: 'cyc_r', 0x3fe8cc: 'cyc_l', 0x3fe8e4: 'cyc_l', 0x3fe8ec: 'cyc_r'}

# (vaddr, original word, new word or a label to call/jump) - checked against the program
J = lambda a: 0x08000000 | (a >> 2)          # noqa: E731
JAL = lambda a: 0x0C000000 | (a >> 2)        # noqa: E731
NOP = 0
SITES_FIXED = {
    # up: sel-1, below 0 -> 14 (was: 0 -> 14)          slt v1, v0, zero ; movn v0, a0, v1
    0x16f96c: (0x0002182a, 0x0040182a), 0x16f970: (0x0083100a, 0x0083100b),
    # down: (sel+1) % 15 and 0 stays (was: 0 -> 1)
    0x16fa18: (0x0043200a, NOP),
    # updateStatus: cards 0..14
    0x16f61c: (0x24100001, 0x24100000),
    # preUpdateSliders: the two cards before (slt v0, s0, s2 ; movn s0, s3, v0) ...
    0x16e530: (0x0250102a, 0x0212102a), 0x16e534: (0x0262800a, 0x0262800b),
    0x16e55c: (0x0250102a, 0x0212102a), 0x16e560: (0x0262800a, 0x0262800b),
    # ... and after (s4 = v1 % 15, 0 stays)
    0x16e5c0: (0x0260a02d, 0x0060a02d), 0x16e600: (0x0260a02d, 0x0060a02d), 0x16e640: (0x0260a02d, 0x0060a02d),
    0x16e680: (0x0272180a, NOP),
    # drawStatus: the same
    0x16e71c: (0x0292102a, 0x0254102a), 0x16e720: (0x0202900a, 0x0202900b),
    0x16e748: (0x0282182a, 0x0054182a), 0x16e74c: (0x0203100a, 0x0203100b),
    0x16e7c0: (0x0262180a, NOP), 0x16e808: (0x0262f00a, NOP), 0x16e848: (0x0262b00a, NOP), 0x16e888: (0x0274180a, NOP),
}


def _w(elf, va):
    return struct.unpack_from('<I', elf, hitpoints.v2o(elf, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xFFFFFFFF)


def _cstr(elf, va, n):
    o = hitpoints.v2o(elf, va)
    e = elf.index(b'\0', o, o + n)
    return elf[o:e].decode('latin1')


DEBUG_LOG = None          # tests: a vaddr; objectiveComplete then logs its ids there (count at +0)


def variant_bytes(variants):
    """Each custom level's record: its 4 folder letters, then name, card texts (the number
    is its card number: 15, 16...) NUL-terminated, cut to their room."""
    out = []
    for k, v in enumerate(variants):
        b = bytearray(v['folder'].upper().encode('latin1')[:4].ljust(4, b'_'))
        b += (v.get('name') or 'NEW MISSION').upper().encode('latin1', 'replace')[:NAME_ROOM - 1] + b'\0'
        for key, _off, room, _d in TEXTS:
            t = str(15 + k) if key == 'number' else (v.get(key) or '')
            b += t.upper().encode('latin1', 'replace')[:room - 1] + b'\0'
        out.append(bytes(b))
    return out


def _path_sites(s, base):
    """Addresses of each 'TEST' in a path string at base."""
    out, i = [], s.find('TEST')
    while i >= 0:
        out.append(base + i)
        i = s.find('TEST', i + 4)
    return out


def _build(elf, texts, name, variants=None):
    """The cave's code and data (bytes) and its labels. variants: the custom levels
    [{'folder', 'name', texts...}] (the first one's texts are the live ones at start)."""
    if variants:
        texts = {k: variants[0].get(k) for k, *_r in TEXTS}
        texts['number'] = '15'
        name = (variants[0].get('name') or 'NEW MISSION').upper()
    folder0 = (variants[0]['folder'] if variants else FOLDER).upper()
    nvar = len(variants or [])
    a = Asm(BASE)

    # ---- factory: level 0 -> a Key West level with our vtable and paths
    a.label('fact')
    a.bne('s1', 'zero', 'fact_ret')
    a.nop()
    a.addiu('a0', 'zero', 0x10)
    a.lui('a1', KW_SIZE >> 16)
    a.ori('a1', 'a1', KW_SIZE & 0xffff)
    a.jal(MALLOC_ALIGN)
    a.nop()
    a.jal(KW_CTOR)
    a.move('a0', 'v0')
    a.move('s2', 'v0')
    a.lui('t1', 1)
    a.addu('t1', 's2', 't1')
    a.li('t0', 'vt')
    a.sw('t0', 0x3a3c, 't1')                          # +0x13a3c: the vtable
    for k, (off, _p) in enumerate(FIELDS):
        a.lui('t1', 1)
        a.addu('a0', 's2', 't1')
        a.addiu('a0', 'a0', off - 0x10000)
        a.li('a1', f'path{k}')
        a.jal(STRCPY)
        a.nop()
    a.j(0x1a7628)                                     # the factory's common exit (s2 = level)
    a.nop()
    a.label('fact_ret')
    a.jr('ra')
    a.nop()

    # ---- objectiveComplete(this, id, player): base, then Objective 0..9 -> objective 0..9
    a.label('objc')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0x10, 'sp')
    a.sd('s0', 0, 'sp')
    a.sd('s1', 8, 'sp')
    a.move('s0', 'a0')
    if DEBUG_LOG:
        a.li('t1', DEBUG_LOG)
        a.lw('t2', 0, 't1')
        a.addiu('t3', 't2', 1)
        a.sw('t3', 0, 't1')
        a.andi('t2', 't2', 15)
        a.sll('t2', 't2', 2)
        a.addu('t2', 't1', 't2')
        a.sw('a1', 4, 't2')
    a.jal(LEVEL_OBJC)
    a.move('s1', 'a1')
    a.word(0x2e28000a)                                # sltiu t0, s1, 10
    a.beq('t0', 'zero', 'objc_out')
    a.lui('t1', 1)
    a.addu('t1', 's0', 't1')
    a.lw('a0', 0x2304, 't1')                          # the player
    a.beq('a0', 'zero', 'objc_out')
    a.move('a1', 's1')
    a.jal(PLAYER_OBJC)
    a.addiu('a2', 'zero', 1)
    a.label('objc_out')
    a.ld('ra', 0x10, 'sp')
    a.ld('s0', 0, 'sp')
    a.ld('s1', 8, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)

    # ---- card 0 (end of ShMenu1::buildStatus; v0 = card 14, fp = the menu)
    a.label('card0')
    a.sw('a0', 0x298, 'v0')                           # the instruction this call replaced
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0x10, 'sp')
    a.jal(MALLOC)
    a.addiu('a0', 'zero', 0x29c)
    a.move('s0', 'v0')
    a.sw('s0', 0x94, 'fp')                            # cards[0]
    a.lw('s1', 0xcc, 'fp')                            # card 14: copied (sprites are positioned before each draw)
    a.move('t0', 'zero')
    a.label('c0_copy')
    a.addu('t1', 's1', 't0')
    a.lw('t2', 0, 't1')
    a.addu('t1', 's0', 't0')
    a.sw('t2', 0, 't1')
    a.addiu('t0', 't0', 4)
    a.word(0x290a029c)                                # slti t2, t0, 0x29c
    a.bne('t2', 'zero', 'c0_copy')
    a.nop()
    a.addiu('a0', 'zero', 0x10)                       # its own flip card (position + animation state)
    a.jal(MALLOC_ALIGN)
    a.addiu('a1', 'zero', 0x48)
    a.move('a0', 'v0')
    a.li('a1', MID_PICS[0])
    a.li('a2', MID_PICS[1])
    a.li('a3', MID_PICS[2])
    a.move('t0', 'a1')
    a.move('t1', 'a2')
    a.addiu('t2', 'zero', 0x3c)
    a.jal(FLIPCARD)
    a.addiu('t3', 'zero', 0x78)
    a.sw('v0', 0x1c, 's0')
    for key, off, _room, _d in TEXTS:
        a.addiu('a0', 's0', off)
        a.li('a1', f'txt_{key}')
        a.jal(STRCPY)
        a.nop()
    a.sw('zero', 0x294, 's0')                         # no agent points needed
    a.ld('ra', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)

    # ---- isLevelOpen: levels 0 and 1 always open
    a.label('isopen')
    a.word(0x2ca80002)                                # sltiu t0, a1, 2
    a.beq('t0', 'zero', 'isopen_go')
    a.nop()
    a.jr('ra')
    a.addiu('v0', 'zero', 1)
    a.label('isopen_go')
    a.j(0x16f878)
    a.nop()

    # ---- getNextMenu (asked when X is pressed; the menu's x() only runs when it names
    # another menu): level 0 runs x() here - it starts the mission - and stays put
    a.label('nextm')
    a.bne('a1', 'zero', 'nextm_go')
    a.nop()
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.jal(0x16f7c8)                                   # ShMenu1::x(this)
    a.nop()
    a.ld('ra', 0, 'sp')
    a.addiu('sp', 'sp', 0x10)
    a.jr('ra')
    a.move('v0', 'zero')
    a.label('nextm_go')
    a.j(IS_OPEN)
    a.nop()

    # ---- ShMenu1::x: for level 0 change state like the briefing menu's X, then vkGetTime
    a.label('menux')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.lui('t0', 0x37)
    a.lw('t0', 0x405c, 't0')
    a.bne('t0', 'zero', 'menux_out')
    a.nop()
    a.jal(INSTANCE)
    a.nop()
    a.jal(CHANGE_STATE)
    a.move('a0', 'v0')
    a.label('menux_out')
    a.ld('ra', 0, 'sp')
    a.j(VKGETTIME)
    a.addiu('sp', 'sp', 0x10)

    # ---- the loading screen's 9 lines (ShLoadLevelState::drawBackground: table + (level-1)
    # * 0x24 with the table in s0): level 0 reads our own row
    a.label('hintlvl')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.jal(0x12f310)                                   # getNextLevel (a0 = the game)
    a.nop()
    a.bne('v0', 'zero', 'hint_out')
    a.nop()
    a.li('s0', 'hints')
    a.addiu('s0', 's0', 0x24)                         # the game adds (0 - 1) * 0x24: our row
    a.label('hint_out')
    a.ld('ra', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x10)

    # ---- L1/R1 on card 15: the next / previous custom level (see the module notes)
    if nvar > 1:
        a.label('cyc_r')
        a.b('cyc')
        a.addiu('t9', 'zero', 1)
        a.label('cyc_l')
        a.addiu('t9', 'zero', -1)
        a.label('cyc')
        a.lui('t0', SEL_LEVEL >> 16)
        a.lw('t0', SEL_LEVEL & 0xffff, 't0')
        a.bne('t0', 'zero', 'cyc_ret')
        a.nop()
        a.addiu('sp', 'sp', -0x30)
        a.sd('ra', 0x20, 'sp')
        a.sd('s0', 0, 'sp')
        a.sd('s1', 8, 'sp')
        a.sd('s2', 0x10, 'sp')
        a.move('s2', 'a0')
        a.li('t1', 'cur')
        a.lw('t2', 0, 't1')
        a.addu('t2', 't2', 't9')
        a.slt('t3', 't2', 'zero')
        a.beq('t3', 'zero', 'cyc_hi')
        a.nop()
        a.addiu('t2', 'zero', nvar - 1)
        a.label('cyc_hi')
        a.slti('t3', 't2', nvar)
        a.bne('t3', 'zero', 'cyc_ok')
        a.nop()
        a.move('t2', 'zero')
        a.label('cyc_ok')
        a.sw('t2', 0, 't1')
        a.li('t1', 'vartab')
        a.sll('t3', 't2', 2)
        a.addu('t1', 't1', 't3')
        a.lw('s0', 0, 't1')
        a.li('s1', 'sites')
        a.label('cyc_site')
        a.lw('t4', 0, 's1')
        a.beq('t4', 'zero', 'cyc_sdone')
        a.nop()
        for i in range(4):
            a.lbu('t5', i, 's0')
            a.sb('t5', i, 't4')
        a.b('cyc_site')
        a.addiu('s1', 's1', 4)
        a.label('cyc_sdone')
        a.addiu('s0', 's0', 4)
        for n, key in enumerate(['name'] + [k for k, *_r in TEXTS]):
            a.li('a0', 'name' if key == 'name' else f'txt_{key}')
            a.jal(STRCPY)
            a.move('a1', 's0')
            a.label(f'cyc_adv{n}')
            a.lbu('t5', 0, 's0')
            a.bne('t5', 'zero', f'cyc_adv{n}')
            a.addiu('s0', 's0', 1)
        a.lw('s1', 0x94, 's2')                         # card 0, shown now
        a.beq('s1', 'zero', 'cyc_snd')
        a.nop()
        for key, off, _room, _d in TEXTS:
            a.addiu('a0', 's1', off)
            a.li('a1', f'txt_{key}')
            a.jal(STRCPY)
            a.nop()
        a.label('cyc_snd')
        a.jal(INSTANCE)
        a.nop()
        a.jal(PLAY_MOVE)
        a.move('a0', 'v0')
        a.ld('ra', 0x20, 'sp')
        a.ld('s0', 0, 'sp')
        a.ld('s1', 8, 'sp')
        a.ld('s2', 0x10, 'sp')
        a.addiu('sp', 'sp', 0x30)
        a.label('cyc_ret')
        a.jr('ra')
        a.nop()

    # ---- data
    while (a.pc - BASE) % 16:
        a.nop()
    a.label('vt')
    vt = bytearray(elf[hitpoints.v2o(elf, KW_VT):hitpoints.v2o(elf, KW_VT) + VT_LEN])
    vt_words = list(struct.unpack(f'<{VT_LEN // 4}I', vt))
    for i, w in enumerate(vt_words):
        if i == 0x14 // 4:
            a.addr_word('objc')
        else:
            a.word(w)
    for k, (_off, p) in enumerate(FIELDS):
        a.label(f'path{k}')
        a.raw(p.replace('TEST', folder0).encode('latin1') + b'\0')
    a.label('hints')                                  # the 9 lines for level 0
    for key in ('brief1', 'brief2', 'brief3', 'brief4', 'brief5', None, None, None, None):
        if key:
            a.addr_word(f'txt_{key}')
        else:
            a.addr_word('empty')
    a.label('empty')
    a.word(0)
    a.label('name')
    a.raw(name.encode('latin1')[:NAME_ROOM - 1].ljust(NAME_ROOM, b'\0'))
    for key, _off, room, _d in TEXTS:
        a.label(f'txt_{key}')
        a.raw((texts.get(key) or '').upper().encode('latin1', 'replace')[:room - 1].ljust(room + (-room % 4), b'\0'))
    if nvar > 1:
        while (a.pc - BASE) % 4:
            a.raw(b'\0')
        a.label('cur')
        a.word(0)
        a.label('sites')                              # every 'TEST' in the level-0 paths
        for va in ELF_PATHS:
            o = hitpoints.v2o(elf, va)
            s = elf[o:elf.index(b'\0', o)].decode('latin1')
            for x in _path_sites(s, va):
                a.word(x)
        pos = {}
        for k, (_off, p) in enumerate(FIELDS):
            pos[k] = _path_sites(p, 0)
        for k, offs in pos.items():
            for i in offs:
                a._emit(lambda pc, k=k, i=i: a.labels[f'path{k}'] + i)
        a.word(0)
        a.label('vartab')
        for k in range(nvar):
            a.addr_word(f'var{k}')
        for k, rec in enumerate(variant_bytes(variants)):
            a.label(f'var{k}')
            a.raw(rec)
    code = a.assemble()
    assert len(code) <= SIZE, f'custom levels: {len(code)} of {SIZE} bytes (shorter texts or fewer levels)'
    return code, dict(a.labels)


def is_patched(elf):
    return _w(elf, 0x1a73f4) == JAL(BASE)


def get(elf):
    """{'enabled', 'name', texts...} from the program."""
    out = {'enabled': is_patched(elf), 'name': 'NEW MISSION'}
    out.update({k: d for k, _o, _r, d in TEXTS})
    if out['enabled']:
        _c, L = _build(elf, {}, '')
        out['name'] = _cstr(elf, L['name'], NAME_ROOM)
        for key, _off, room, _d in TEXTS:
            out[key] = _cstr(elf, L[f'txt_{key}'], room + 4)
    return out


def patch(elf, orig, texts=None, name=None, variants=None):
    """The slot on (or its texts changed). variants: every custom level in card order
    [{'folder', 'name', texts...}]; without it one level in TEST with texts/name."""
    if variants:
        t, nm = {}, ''
    else:
        cur = get(elf)
        t = {k: cur[k] for k, *_r in TEXTS}
        t.update({k: v for k, v in (texts or {}).items() if k in t})
        nm = (name if name is not None else cur['name']) or 'NEW MISSION'
    for va in ELF_PATHS:
        o = hitpoints.v2o(orig, va)
        assert b'TEST' in orig[o:orig.index(b'\0', o)], f'unexpected program at {va:#x}'
    for va, fn in VT_SITES.items():
        assert _w(orig, va) == fn, f'unexpected program at {va:#x}'
    for va, (old, _new) in SITES_FIXED.items():
        w = _w(orig, va)
        assert w == old, f'unexpected program at {va:#x}: {w:#010x}'
    for va in HINT_CALLS:
        assert _w(orig, va) == JAL(0x12f310), f'unexpected program at {va:#x}'
    code, L = _build(orig, t, nm.upper(), variants)
    b = bytearray(elf)
    folder0 = (variants[0]['folder'] if variants else FOLDER).upper().encode('latin1')
    for va in ELF_PATHS:                              # the first custom level's folder and stem
        o = hitpoints.v2o(orig, va)
        e = orig.index(b'\0', o)
        b[o:e] = orig[o:e].replace(b'TEST', folder0)
    for va, fn in VT_SITES.items():                   # L1/R1/Left/Right on the mission cards
        _put(b, va, L[VT_DIR[va]] if variants and len(variants) > 1 else fn)
    o = hitpoints.v2o(b, BASE)
    b[o:o + len(code)] = code
    b[o + len(code):o + SIZE] = orig[o + len(code):o + SIZE]
    if DEBUG_LOG:
        d = hitpoints.v2o(b, DEBUG_LOG)
        b[d:d + 0x44] = bytes(0x44)
    for va, (_old, new) in SITES_FIXED.items():
        _put(b, va, new)
    _put(b, 0x1a73f4, JAL(L['fact']))                 # was beqz s1 (delay slot move s2, zero stays)
    _put(b, 0x16e4c4, JAL(L['card0']))                # was addiu a0, zero, 4 ...
    _put(b, 0x16e4c8, 0x24040004)                     # ... now in the delay slot (the cave stores it)
    _put(b, 0x16f870, J(L['isopen']))                 # was beq a1, v0 (level 1 open)
    _put(b, 0x16f8d4, JAL(L['nextm']))                # getNextMenu's isLevelOpen call
    _put(b, 0x16f824, JAL(L['menux']))                # ShMenu1::x's vkGetTime call
    for va in HINT_CALLS:                             # the loading screen's lines
        _put(b, va, JAL(L['hintlvl']))
    hi, lo = (L['name'] + 0x8000) >> 16, L['name'] & 0xffff
    _put(b, 0x175b3c, (_w(orig, 0x175b3c) & 0xFFFF0000) | hi)    # getLevelName(0)
    _put(b, 0x175b44, (_w(orig, 0x175b44) & 0xFFFF0000) | lo)
    return bytes(b)


def restore(elf, orig):
    b = bytearray(elf)
    o = hitpoints.v2o(b, BASE)
    b[o:o + SIZE] = orig[o:o + SIZE]
    for va in list(SITES_FIXED) + HINT_CALLS + list(VT_SITES) + [0x1a73f4, 0x16e4c4, 0x16e4c8, 0x16f870, 0x16f8d4, 0x16f824, 0x175b3c, 0x175b44]:
        _put(b, va, _w(orig, va))
    for va in ELF_PATHS:
        o = hitpoints.v2o(orig, va)
        e = orig.index(b'\0', o)
        b[o:e] = orig[o:e]
    return bytes(b)
