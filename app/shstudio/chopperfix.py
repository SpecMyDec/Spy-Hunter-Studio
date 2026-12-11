"""The IES choppers work in any level (research: static RE of SLUS_200.56, 2026-12-08).

How the game does it. Only some levels' own initEntities give the choppers their behaviour
(the 2-player branches of PG1, FR1, FR2, GE2 and EN2 for IES_chopper_turbo.vk; the story
branches of KW2, MID and VE2 for IES_chopper_gate.vk). For every OBJECTS target whose type is
findTarget("<model>"), they build a drive-through line - vkMatrix makeIdent, setXYZ(x, y, z),
setHPR(h + 90, p, r), preTrans(0, +-3.5, -11): 7 units wide, 11 below the model's origin,
across its heading - and `new ShWaypointTrigger(p1, p2, 8.0, id)` (mallocAlign(0x10, 0x60),
ctor 0x1e3de0); and, unless (gGame+0x10 & 0xf000), switch the chopper's collision off
(ShTarget instance list: node vtable +0x1e0 = setColliderMask(0)). ShWaypointTrigger::trigger
calls the level's objectiveComplete(id, player); the 2-player levels refill the turbo there
(player+0xc38 = 1.5 when player+0xd04 == 0). Placed in any other level, the turbo chopper
was solid and gave nothing.

The patch (built into the disc when a level places one of them):
* ShLevel::initEntities (0x154038, the first call of every level's initEntities) ends with
  `j readLevelNPC` (0x154054): that jump goes to INIT, which calls readLevelNPC, then builds
  the line for every IES_chopper_turb (id TURBO_ID) and switches both choppers' collision off.
  In the levels that do it themselves this happens twice: a second trigger refilling a full
  turbo and a collider mask already 0 change nothing.
* ShLevel::objectiveComplete (0x1575e0, called first by every level's): its first test
  (0x1575fc, 0x157600) goes through OC, which refills the turbo for TURBO_ID, then rejoins.
* The gate chopper's model starts with a vkAnimationNode: KW2, VE2 and MID (story) give it
  attack_helicopter.vkanim (vkAddFilePath vehicles/enemies, loadOrClone, a new
  vkAnimationNode at target+0x100 attached to its node, buildTransformList, setJointAnimation,
  started) - without that it is not drawn. INIT does the same for every gate chopper,
  except in those three levels' story mode (which do it themselves), when the level holds
  the animation (the Studio copies it in with the chopper).
* The gate chopper's gate is not code: ShLevel::objectiveComplete plays a target's TARGET.TXT
  animation (the gate coming out) for ids 100..129 when the target's Objective is id + 50, so
  a Waypoint with Objective = the gate's - 50 in front of it opens it (the Studio adds that).

Cave: ShLoadLevel::saveAI + savePlanes (0x163ee8, 2252 bytes): only ShLoadLevel::saveObjects
calls them, which the release game never calls (hud2d.py uses saveObjects itself)."""
import struct

from . import hitpoints
from .mips import Asm

CAVE, CAVE_SIZE = 0x163ee8, 1380 + 872                # ShLoadLevel::saveAI + savePlanes (dead)
INIT_SITE, INIT_WORD = 0x154054, 0x08059ad6          # j readLevelNPC (0x166b58)
OC_SITE = 0x1575fc                                   # addiu v0,a1,-0x64 ; sltiu v0,v0,0x1e
OC_WORDS = (0x24a2ff9c, 0x2c42001e)
OC_BACK = 0x157604
READ_NPC = 0x166b58
FIND_TARGET = 0x1e1718
MAKE_IDENT, SET_XYZ, SET_HPR, PRE_TRANS = 0x2709b8, 0x270c38, 0x270cc8, 0x2715e0
MALLOC_ALIGN, WAYPOINT_CTOR, STRCMP = 0x283348, 0x1e3de0, 0x304734
TURBO_MODEL, GATE_MODEL = 0x3c0b70, 0x3eaad0          # 'IES_chopper_turbo.vk', 'IES_chopper_gate.vk' in .rodata
GGAME = 0x356258                                      # lui 0x35 / lw 0x6258
TARGETS_N, TARGETS = 0x386644, 0x386648               # ShTarget$mInstanceList count, entries
TURBO_ID = 777
SEL_LEVEL = 0x37405c                                  # the level being played (newslot.LEVEL order)
GATE_OWN_LEVELS = (12, 13, 14)                        # KW2, VE2, MID: their story code animates the gate chopper
DATA_ROOT, ENEMIES = 0x3eaae8, 0x3eaaf8               # '../rom/ps2/data', '.../vehicles/enemies'
EMPTY, HELI_ANIM = 0x3df228, 0x3eab20                 # '', 'attack_helicopter.vkanim'
REMOVE_PATH, ADD_PATH, SET_TEX_PATH = 0x27f328, 0x27f478, 0x2b6c80
LOAD_ANIM, MALLOC, ANIM_NODE = 0x25b878, 0x2833b0, 0x259a78
BUILD_XFORMS, SET_JOINT_ANIM = 0x259ff8, 0x25a430
HELI_ANIM_NAME = 'attack_helicopter.vkanim'
# the drive-through sound (the 2-player levels' objectiveComplete: asUtilCreateFx(wave, 0x40, 0, 0x10,
# at the player, 1.0, 1.0, 100.0, 0.2) right after the refill; the wave is loaded by those levels'
# constructors - EN2 0x1230f4 - from AUDIO.MPK sfx/, so any level can load it)
AUDIO_INSTANCE, LOAD_WAVE, CREATE_FX = 0x1039d8, 0x103fe0, 0x206cc0
TURBO_WAVE = 0x3c0918                                 # 'FX_AMB_Invisible2.vag' in .rodata
# in 2-player these levels' own objectiveComplete refill + play the sound for ANY objective, from
# their own triggers: INIT adds none there (a second trigger would play it twice). The class is told
# by level+0x13a3c, which each level class' constructor sets to its own data.
OWN_TURBO_CLASSES = (0x4450f8, 0x3cd068, 0x3ccf98, 0x3db578, 0x3c0ba8)   # PG1, FR1, FR2, GE2, EN2
TYPES = ('IES_chopper_turb', 'IES_chopper_gate')
DEBUG = False                                         # tests only: count turbo triggers (CAVE + 0x880), sounds (+0x888)


def _vcall(a, obj, off):
    """a0 = obj + adjust; jalr the function at vtable+off (vtable at obj+4); a1/f12 set before."""
    a.lw('v0', 4, obj)
    a.lh('a0', off, 'v0')
    a.lw('v0', off + 4, 'v0')
    a.jalr('v0')
    a.addu('a0', obj, 'a0')


def _code():
    a = Asm(CAVE)
    # ---- INIT: after ShLevel::initEntities' readLevelNPC (a0, a1, a2 = its arguments;
    # a2 = level + 0x12884)
    a.label('init')
    a.addiu('sp', 'sp', -0xd0)
    a.sd('ra', 0xb0, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4')):
        a.sd(r, 0x80 + 8 * i, 'sp')
    a.lui('v1', 1)
    a.ori('v1', 'v1', 0x2884)
    a.jal(READ_NPC)
    a.subu('s3', 'a2', 'v1')                          # s3 = the level
    a.li('v0', 'wave')
    a.sw('zero', 0, 'v0')                             # no sound loaded for this level yet
    a.li('v0', GGAME)                                 # 2-player in a level that does it itself: skip
    a.lw('v0', 0, 'v0')
    a.lw('v0', 0x10, 'v0')
    a.andi('v0', 'v0', 0xf00)
    a.beq('v0', 'zero', 't_own')
    a.lui('v0', 1)
    a.addu('v0', 's3', 'v0')
    a.lw('v1', 0x3a3c, 'v0')
    for c in OWN_TURBO_CLASSES:
        a.li('v0', c)
        a.beq('v1', 'v0', 'coll')
        a.nop()
    a.label('t_own')
    a.li('a0', TURBO_MODEL)
    a.jal(FIND_TARGET)
    a.nop()
    a.move('s2', 'v0')                                # the turbo chopper's type index
    a.move('s1', 'zero')
    a.label('t_loop')                                 # the level's OBJECTS targets
    a.lui('v0', 1)
    a.addu('v0', 's3', 'v0')
    a.lw('v1', 0x2e64, 'v0')
    a.lw('v0', 0x44, 'v1')
    a.slt('v0', 's1', 'v0')
    a.beq('v0', 'zero', 'coll')
    a.nop()
    a.lw('v1', 0x40, 'v1')
    a.sll('v0', 's1', 2)
    a.addu('v0', 'v0', 'v1')
    a.lw('s0', 0, 'v0')
    a.lw('v1', 0x28, 's0')
    a.bne('v1', 's2', 't_next')
    a.nop()
    a.li('v0', 'wave')                                # the first turbo chopper: load the sound
    a.lw('v0', 0, 'v0')
    a.bne('v0', 'zero', 't_line')
    a.nop()
    a.jal(AUDIO_INSTANCE)
    a.nop()
    a.move('a0', 'v0')
    a.li('a1', TURBO_WAVE)
    a.jal(LOAD_WAVE)
    a.nop()
    a.li('v1', 'wave')
    a.sw('v0', 0, 'v1')
    a.label('t_line')
    for side, store in ((3.5, 0x60), (-3.5, 0x70)):  # the line's two ends, as the levels do
        a.jal(MAKE_IDENT)
        a.move('a0', 'sp')
        a.move('a0', 'sp')
        a.lwc1('f12', 0x38, 's0')
        a.lwc1('f13', 0x3c, 's0')
        a.jal(SET_XYZ)
        a.lwc1('f14', 0x40, 's0')
        a.lwc1('f12', 0x44, 's0')
        a.lif('f0', 90.0)
        a.add_s('f12', 'f12', 'f0')
        a.lwc1('f13', 0x48, 's0')
        a.lwc1('f14', 0x4c, 's0')
        a.jal(SET_HPR)
        a.move('a0', 'sp')
        a.move('a0', 'sp')
        a.mtc1('zero', 'f12')
        a.lif('f13', side)
        a.lif('f14', -11.0)
        a.jal(PRE_TRANS)
        a.nop()
        for k in range(3):
            a.lwc1('f0', 0x30 + 4 * k, 'sp')
            a.swc1('f0', store + 4 * k, 'sp')
        a.lif('f0', 1.0)
        a.swc1('f0', store + 12, 'sp')
    a.addiu('a0', 'zero', 0x10)
    a.jal(MALLOC_ALIGN)
    a.addiu('a1', 'zero', 0x60)
    a.beq('v0', 'zero', 't_next')
    a.move('a0', 'v0')
    a.addiu('a1', 'sp', 0x60)
    a.addiu('a2', 'sp', 0x70)
    a.lif('f12', 8.0)
    a.jal(WAYPOINT_CTOR)
    a.addiu('a3', 'zero', TURBO_ID)
    a.label('t_next')
    a.b('t_loop')
    a.addiu('s1', 's1', 1)
    # collision off for both choppers (as the levels do, not in the modes they skip)
    a.label('coll')
    a.li('v0', GGAME)
    a.lw('v0', 0, 'v0')
    a.lw('v0', 0x10, 'v0')
    a.andi('v0', 'v0', 0xf000)
    a.bne('v0', 'zero', 'done')
    a.nop()
    a.li('v0', TARGETS_N)
    a.lw('s2', 0, 'v0')
    a.move('s1', 'zero')
    a.label('c_loop')
    a.slt('v0', 's1', 's2')
    a.beq('v0', 'zero', 'done')
    a.nop()
    a.li('v0', TARGETS)
    a.sll('v1', 's1', 2)
    a.addu('v0', 'v0', 'v1')
    a.lw('s0', 0, 'v0')
    a.lw('v1', 0x20, 's0')                            # its node: getName()
    a.lw('v0', 4, 'v1')
    a.lh('a0', 0x78, 'v0')
    a.lw('v0', 0x7c, 'v0')
    a.jalr('v0')
    a.addu('a0', 'v1', 'a0')
    a.move('s4', 'v0')
    a.move('a0', 's4')
    a.li('a1', TURBO_MODEL)
    a.jal(STRCMP)
    a.nop()
    a.beq('v0', 'zero', 'c_off')
    a.move('a0', 's4')
    a.li('a1', GATE_MODEL)
    a.jal(STRCMP)
    a.nop()
    a.bne('v0', 'zero', 'c_next')
    a.nop()
    a.jal('gate_anim')
    a.nop()
    a.label('c_off')
    a.lw('v1', 0x20, 's0')
    a.lw('v0', 4, 'v1')
    a.lh('a0', 0x1e0, 'v0')
    a.lw('v0', 0x1e4, 'v0')
    a.addu('a0', 'v1', 'a0')
    a.jalr('v0')                                      # setColliderMask(0)
    a.move('a1', 'zero')
    a.label('c_next')
    a.b('c_loop')
    a.addiu('s1', 's1', 1)
    a.label('done')
    a.ld('ra', 0xb0, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4')):
        a.ld(r, 0x80 + 8 * i, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0xd0)

    # ---- gate_anim (s0 = a gate chopper's ShTarget): its rotor animation, as KW2's code does
    a.label('gate_anim')
    a.addiu('sp', 'sp', -0x30)
    a.sd('ra', 0x20, 'sp')
    a.sd('s5', 0x10, 'sp')
    a.sd('s6', 0, 'sp')
    a.lw('v0', 0x100, 's0')
    a.bne('v0', 'zero', 'ga_out')                     # it has one already
    a.li('v0', SEL_LEVEL)
    a.lw('v1', 0, 'v0')
    a.li('v0', GGAME)
    a.lw('v0', 0, 'v0')
    a.lw('v0', 0x10, 'v0')
    a.andi('v0', 'v0', 0xf00)
    a.bne('v0', 'zero', 'ga_go')                      # 2-player: no level does it
    for n in GATE_OWN_LEVELS:
        a.addiu('v0', 'zero', n)
        a.beq('v1', 'v0', 'ga_out')
        a.nop()
    a.label('ga_go')
    a.li('a0', DATA_ROOT)
    a.jal(REMOVE_PATH)
    a.nop()
    a.li('a0', ENEMIES)
    a.jal(ADD_PATH)
    a.nop()
    a.li('a0', EMPTY)
    a.jal(SET_TEX_PATH)
    a.nop()
    a.li('a0', HELI_ANIM)
    a.jal(LOAD_ANIM)
    a.nop()
    a.move('s5', 'v0')                                # the animation (0: not in this level)
    a.li('a0', ENEMIES)
    a.jal(REMOVE_PATH)
    a.nop()
    a.li('a0', DATA_ROOT)
    a.jal(ADD_PATH)
    a.nop()
    a.beq('s5', 'zero', 'ga_out')
    a.addiu('v0', 'zero', 2)
    a.sw('v0', 0x54, 's0')
    a.jal(MALLOC)
    a.addiu('a0', 'zero', 0x3c)
    a.beq('v0', 'zero', 'ga_out')
    a.nop()
    a.jal(ANIM_NODE)
    a.move('a0', 'v0')
    a.sw('v0', 0x100, 's0')
    a.lw('v1', 0x20, 's0')                            # attached to the target's node
    a.move('a1', 'v0')
    a.lw('v0', 4, 'v1')
    a.lh('a0', 0x170, 'v0')
    a.lw('v0', 0x174, 'v0')
    a.jalr('v0')
    a.addu('a0', 'v1', 'a0')
    a.lw('a0', 0x100, 's0')
    a.jal(BUILD_XFORMS)
    a.move('a1', 's5')
    a.lw('a0', 0x100, 's0')
    a.jal(SET_JOINT_ANIM)
    a.move('a1', 's5')
    # started, looping, at full speed (KW2 0x150118-0x150204)
    a.lw('s6', 0x100, 's0')
    a.lw('v1', 0x20, 's6')
    a.beq('v1', 'zero', 'ga_b')
    a.nop()
    a.addiu('a1', 'zero', 1)
    _vcall(a, 'v1', 0x128)
    a.lw('v1', 0x20, 's6')
    a.beq('v1', 'zero', 'ga_b')
    a.nop()
    a.lif('f12', 1.0)
    _vcall(a, 'v1', 0x148)
    a.label('ga_b')
    a.lw('v1', 0x20, 's6')
    a.beq('v1', 'zero', 'ga_c')
    a.nop()
    a.mtc1('zero', 'f12')
    _vcall(a, 'v1', 0x138)
    a.lw('v1', 0x20, 's6')
    a.mtc1('zero', 'f12')
    _vcall(a, 'v1', 0x100)
    a.label('ga_c')
    a.move('a1', 'zero')
    a.move('a2', 'zero')
    _vcall(a, 's6', 0xb8)
    a.lw('v1', 0x20, 's6')
    a.beq('v1', 'zero', 'ga_d')
    a.nop()
    a.lif('f12', 1.0)
    _vcall(a, 'v1', 0xf0)
    a.label('ga_d')
    a.addiu('v0', 'zero', 1)
    a.sw('v0', 0x34, 's6')
    a.label('ga_out')
    a.ld('ra', 0x20, 'sp')
    a.ld('s5', 0x10, 'sp')
    a.ld('s6', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x30)

    # ---- OC: ShLevel::objectiveComplete(a0 level, a1 id, a2 player number), first test
    # (its prologue has run up to 0x1575f8; s0 is not saved yet: only a0-a2 are live)
    a.label('oc')
    a.addiu('v0', 'zero', TURBO_ID)
    a.bne('a1', 'v0', 'oc_back')
    a.nop()
    a.addiu('sp', 'sp', -0x50)
    a.sd('ra', 0x40, 'sp')
    a.sd('a0', 0x30, 'sp')
    a.sd('a1', 0x28, 'sp')
    a.sd('a2', 0x20, 'sp')
    a.sd('s0', 0x18, 'sp')
    a.sll('v0', 'a2', 2)
    if DEBUG:                                         # tests: count the turbo triggers at CAVE + 0x880
        a.li('v1', CAVE + 0x880)
        a.lw('t0', 0, 'v1')
        a.addiu('t0', 't0', 1)
        a.sw('t0', 0, 'v1')
        a.sw('a2', 4, 'v1')
    a.addu('v0', 'v0', 'a0')
    a.lui('v1', 1)
    a.addu('v0', 'v0', 'v1')
    a.lw('s0', 0x2304, 'v0')                          # the player
    a.beq('s0', 'zero', 'oc_out')
    a.nop()
    a.lw('v1', 0xd04, 's0')
    a.bne('v1', 'zero', 'oc_out')
    a.nop()
    a.lif('f0', 1.5)
    a.swc1('f0', 0xc38, 's0')                         # full turbo
    a.li('v0', 'wave')
    a.lw('v0', 0, 'v0')
    a.beq('v0', 'zero', 'oc_out')
    a.nop()
    a.lw('v0', 0xc8, 's0')                            # where the player is (as the 2-player levels do)
    a.lh('a1', 0x80, 'v0')
    a.lw('v0', 0x84, 'v0')
    a.move('a0', 'sp')
    a.jalr('v0')
    a.addu('a1', 's0', 'a1')
    a.li('v0', 'wave')
    a.lw('a0', 0, 'v0')
    a.lif('f12', 1.0)
    a.mov_s('f13', 'f12')
    a.addiu('a1', 'zero', 0x40)
    a.lif('f14', 100.0)
    a.lui('at', 0x3e4c)                               # 0.2, as the levels write it
    a.ori('at', 'at', 0xcccd)
    a.mtc1('at', 'f15')
    a.move('a2', 'zero')
    a.addiu('a3', 'zero', 0x10)
    a.jal(CREATE_FX)
    a.move('t0', 'sp')
    if DEBUG:                                         # tests: sounds played at CAVE + 0x888
        a.li('v1', CAVE + 0x888)
        a.lw('t0', 0, 'v1')
        a.addiu('t0', 't0', 1)
        a.sw('t0', 0, 'v1')
    a.label('oc_out')
    a.ld('ra', 0x40, 'sp')
    a.ld('a0', 0x30, 'sp')
    a.ld('a1', 0x28, 'sp')
    a.ld('a2', 0x20, 'sp')
    a.ld('s0', 0x18, 'sp')
    a.addiu('sp', 'sp', 0x50)
    a.label('oc_back')
    a.addiu('v0', 'a1', -0x64)                        # the two instructions the jump replaced
    a.j(OC_BACK)
    a.sltiu('v0', 'v0', 0x1e)
    a.label('wave')                                   # the sound's handle (this level's)
    a.word(0)
    code = a.assemble()
    assert len(code) <= CAVE_SIZE, len(code)
    return code, dict(a.labels)


def needed(objects_texts):
    """Does any level place one of the choppers (OBJECTS texts)?"""
    return any(t in txt for txt in objects_texts for t in TYPES)


def check(orig):
    o = hitpoints.v2o(orig, INIT_SITE)
    if struct.unpack_from('<I', orig, o)[0] != INIT_WORD:
        raise ValueError('IES choppers: unexpected word at ShLevel::initEntities')
    o = hitpoints.v2o(orig, OC_SITE)
    if struct.unpack_from('<2I', orig, o) != OC_WORDS:
        raise ValueError('IES choppers: unexpected words at ShLevel::objectiveComplete')
    for s, va in ((b'IES_chopper_turbo.vk\0', TURBO_MODEL), (b'IES_chopper_gate.vk\0', GATE_MODEL),
                  (b'attack_helicopter.vkanim\0', HELI_ANIM), (b'../rom/ps2/data/vehicles/enemies\0', ENEMIES),
                  (b'../rom/ps2/data\0', DATA_ROOT)):
        o = hitpoints.v2o(orig, va)
        if orig[o:o + len(s)] != s:
            raise ValueError('IES choppers: model names not where expected')


def patch(elf, orig):
    check(orig)
    code, lab = _code()
    b = bytearray(elf)
    o = hitpoints.v2o(elf, CAVE)
    b[o:o + CAVE_SIZE] = code + bytes(CAVE_SIZE - len(code))
    struct.pack_into('<I', b, hitpoints.v2o(elf, INIT_SITE), (2 << 26) | (lab['init'] >> 2))
    struct.pack_into('<2I', b, hitpoints.v2o(elf, OC_SITE), (2 << 26) | (lab['oc'] >> 2), 0)
    return bytes(b)
