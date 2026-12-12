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

* STEALTH GATES (research 2026-12-11). KW2, VE2 and MID (story) build a drive-through line per
  gate chopper with id 65; their objectiveComplete for 65 (KW2 0x150b08) sets the level timer
  level+0x12e34 = getElapsedTime(gGame) + 45 / 10 / 20 s, takes player 1 off the enemies'
  target list (vkList level+0x12e58: data, count, u16 cap), plays the whoosh and sets
  player+0xd60 = 0 (ShPlayer::updateStealth fades the car out: 3 visible, 0 going, 2 hidden,
  1 coming back); their update ends it (back on the list, +0xd60 = 1) and writes the countdown
  'STEALTH CHARGE ENDS IN %d' (table 0x360870 by gLanguage, "%s %d" 0x3eab68) into
  0x361920, which ShLevel::draw shows while level+0x12e34 > 0.
  Here, in every other level (and 2-player), INIT gives each gate chopper its own line, id
  GATE_ID0 + k; OC hides the player who drove through (per player, not only player 1) for the
  gate's time; UPD (a hook at the start of ShLevel::update, 0x1546f0, which every level's
  update calls first) ends it and keeps the countdown, using the level timer only when the
  level is not using it. The Studio's per-gate times (settings 'stealth_times') are built in
  as a table of (x, y, seconds): INIT matches each gate by position. In KW2 / VE2 / MID story a
  time set in the Studio replaces the level's own (OC notes it for the gate nearest the player
  on id 65; UPD writes it into the level timer the level has just set).
  In 2-player PG1 / FR1 / FR2 / GE2 / EN2 the level also refills the turbo for a stealth gate
  (those levels refill for any objective in 2-player).

Cave: ShLoadLevel::saveTargets ... saveStartPos (0x1647b8-0x166b58, 9120 bytes): only
ShLoadLevel::saveObjects calls them, which the release game never calls (hud2d.py uses
saveObjects itself). (Until 1.25 the patch used saveAI + savePlanes, 0x163ee8.)"""
import struct

from . import hitpoints
from .mips import Asm

CAVE, CAVE_SIZE = 0x1647b8, 0x166b58 - 0x1647b8       # ShLoadLevel::saveTargets ... saveStartPos (dead)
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
DEBUG = False                                         # tests only: counters at DEBUG_AT (turbo triggers, player,
DEBUG_AT = CAVE + CAVE_SIZE - 0x20                    # turbo sounds, stealth gates)
# stealth gates
GATE_ID0, MAX_GATES = 780, 16                         # our gates' objective ids: 780 + k
NATIVE_STEALTH_ID = 65                                # KW2 / VE2 / MID's own
DEFAULT_SECONDS = 20.0                                # a gate without a time set (MID's)
NATIVE_SECONDS = {'KW2': 45.0, 'VE2': 10.0, 'MID': 20.0}
GET_ELAPSED, INC_PHYS, SPRINTF = 0x12f7d0, 0x294f78, 0x304208
NO_AUDIO = 0x3469d8
LEVEL_TIMER = 0x2e34                                  # level + 0x12e34 (with lui 1)
GLANG, STEALTH_TEXT = 0x356244, 0x360870
OBJ_MESSAGE, COUNT_FORMAT = 0x361920, 0x3eab68
UPD_SITE, UPD_WORDS, UPD_BACK = 0x1546f0, (0x27bdfee0, 0xffbf0100), 0x1546f8


def _vcall(a, obj, off):
    """a0 = obj + adjust; jalr the function at vtable+off (vtable at obj+4); a1/f12 set before."""
    a.lw('v0', 4, obj)
    a.lh('a0', off, 'v0')
    a.lw('v0', off + 4, 'v0')
    a.jalr('v0')
    a.addu('a0', obj, 'a0')


def _sound(a, player, skip):
    """The whoosh at `player` (asUtilCreateFx as the levels call it), unless audio is off or
    the wave did not load. Uses sp+0 .. sp+0xf for the position."""
    a.li('v0', NO_AUDIO)
    a.lw('v0', 0, 'v0')
    a.bne('v0', 'zero', skip)
    a.li('v0', 'wave')
    a.lw('v0', 0, 'v0')
    a.beq('v0', 'zero', skip)
    a.nop()
    a.lw('v0', 0xc8, player)                          # where the player is
    a.lh('a1', 0x80, 'v0')
    a.lw('v0', 0x84, 'v0')
    a.move('a0', 'sp')
    a.jalr('v0')
    a.addu('a1', player, 'a1')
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
    a.label(skip)


def _player(a, dst, level, num):
    """dst = level's player `num` (register)."""
    a.sll('v0', num, 2)
    a.addu('v0', 'v0', level)
    a.lui('v1', 1)
    a.addu('v0', 'v0', 'v1')
    a.lw(dst, 0x2304, 'v0')


def _slot(a, reg, label, num):
    """reg = &label[num] (a word per player)."""
    a.li(reg, label)
    a.sll('t9', num, 2)
    a.addu(reg, reg, 't9')


def _code(table=()):
    a = Asm(CAVE)

    # ---- INIT: after ShLevel::initEntities' readLevelNPC (a0, a1, a2 = its arguments;
    # a2 = level + 0x12884)
    a.label('init')
    a.addiu('sp', 'sp', -0xe0)
    a.sd('ra', 0xd0, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4', 's5', 's6')):
        a.sd(r, 0x80 + 8 * i, 'sp')
    a.lui('v1', 1)
    a.ori('v1', 'v1', 0x2884)
    a.jal(READ_NPC)
    a.subu('s3', 'a2', 'v1')                          # s3 = the level
    for lab, n in (('wave', 1), ('gcount', 1), ('ends', 2), ('removed', 2), ('hud', 2), ('pend_on', 1)):
        a.li('v0', lab)                               # a new level: nothing loaded or running
        for k in range(n):
            a.sw('zero', 4 * k, 'v0')
    # s5 = no turbo triggers (2-player in a level that makes its own); s6 = the level makes its own
    # stealth gates (KW2, VE2, MID story)
    a.move('s5', 'zero')
    a.move('s6', 'zero')
    a.li('v0', GGAME)
    a.lw('v0', 0, 'v0')
    a.lw('v0', 0x10, 'v0')
    a.andi('v0', 'v0', 0xf00)
    a.bne('v0', 'zero', 'i_mp')
    a.nop()
    a.li('v0', SEL_LEVEL)
    a.lw('v1', 0, 'v0')
    for n in GATE_OWN_LEVELS:
        a.addiu('v0', 'zero', n)
        a.beq('v1', 'v0', 'i_native')
        a.nop()
    a.b('i_flags')
    a.nop()
    a.label('i_native')
    a.b('i_flags')
    a.addiu('s6', 'zero', 1)
    a.label('i_mp')
    a.lui('v0', 1)
    a.addu('v0', 's3', 'v0')
    a.lw('v1', 0x3a3c, 'v0')
    for c in OWN_TURBO_CLASSES:
        a.li('v0', c)
        a.beq('v1', 'v0', 'i_skip')
        a.nop()
    a.b('i_flags')
    a.nop()
    a.label('i_skip')
    a.addiu('s5', 'zero', 1)
    a.label('i_flags')
    a.li('a0', TURBO_MODEL)
    a.jal(FIND_TARGET)
    a.nop()
    a.move('s2', 'v0')                                # the turbo chopper's type index
    a.li('a0', GATE_MODEL)
    a.jal(FIND_TARGET)
    a.nop()
    a.move('s4', 'v0')                                # the gate chopper's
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
    a.beq('v1', 's2', 'is_turbo')
    a.nop()
    a.beq('v1', 's4', 'is_gate')
    a.nop()
    a.b('t_next')
    a.nop()
    a.label('is_turbo')
    a.bne('s5', 'zero', 't_next')
    a.nop()
    a.jal('need_wave')
    a.nop()
    a.jal('mkline')
    a.addiu('a3', 'zero', TURBO_ID)
    a.b('t_next')
    a.nop()
    a.label('is_gate')                                # note it (position, stealth time); its trigger
    a.jal('need_wave')
    a.nop()
    a.li('t0', 'gcount')
    a.lw('v1', 0, 't0')
    a.slti('t1', 'v1', MAX_GATES)
    a.beq('t1', 'zero', 't_next')
    a.nop()
    a.addiu('t1', 'v1', 1)
    a.sw('t1', 0, 't0')
    a.sll('t1', 'v1', 2)
    a.sll('t2', 'v1', 3)
    a.addu('t1', 't1', 't2')
    a.li('t2', 'gates')
    a.addu('t2', 't2', 't1')                          # t2 = gates[k]: x, y, seconds
    a.lwc1('f4', 0x38, 's0')
    a.lwc1('f5', 0x3c, 's0')
    a.swc1('f4', 0, 't2')
    a.swc1('f5', 4, 't2')
    a.lif('f2', -1.0)                                 # -1: no time set in the Studio
    a.li('t3', 'tbl_n')
    a.lw('t4', 0, 't3')
    a.addiu('t3', 't3', 4)
    a.label('g_l')
    a.beq('t4', 'zero', 'g_d')
    a.nop()
    a.lwc1('f6', 0, 't3')
    a.sub_s('f6', 'f4', 'f6')
    a.mul_s('f6', 'f6', 'f6')
    a.lwc1('f7', 4, 't3')
    a.sub_s('f7', 'f5', 'f7')
    a.mul_s('f7', 'f7', 'f7')
    a.add_s('f6', 'f6', 'f7')
    a.lif('f7', 4.0)                                  # within 2 units
    a.c_lt_s('f6', 'f7')
    a.nop()
    a.bc1f('g_n')
    a.nop()
    a.b('g_d')
    a.lwc1('f2', 8, 't3')
    a.label('g_n')
    a.addiu('t3', 't3', 12)
    a.b('g_l')
    a.addiu('t4', 't4', -1)
    a.label('g_d')
    a.swc1('f2', 8, 't2')
    a.bne('s6', 'zero', 't_next')                     # the level's own trigger (id 65) does it
    a.nop()
    a.jal('mkline')
    a.addiu('a3', 'v1', GATE_ID0)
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
    a.ld('ra', 0xd0, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4', 's5', 's6')):
        a.ld(r, 0x80 + 8 * i, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0xe0)

    # ---- need_wave: the whoosh loaded once per level
    a.label('need_wave')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0x10, 'sp')
    a.li('v0', 'wave')
    a.lw('v0', 0, 'v0')
    a.bne('v0', 'zero', 'nw_out')
    a.nop()
    a.li('v0', NO_AUDIO)                              # LoadWave returns nothing useful then
    a.lw('v0', 0, 'v0')
    a.bne('v0', 'zero', 'nw_out')
    a.nop()
    a.jal(AUDIO_INSTANCE)
    a.nop()
    a.move('a0', 'v0')
    a.li('a1', TURBO_WAVE)
    a.jal(LOAD_WAVE)
    a.nop()
    a.li('v1', 'wave')
    a.sw('v0', 0, 'v1')
    a.label('nw_out')
    a.ld('ra', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)

    # ---- mkline (s0 = the chopper's ShTarget, a3 = the objective id): the drive-through line
    # as the levels build it - 7 wide, 11 below the model, across its heading
    a.label('mkline')
    a.addiu('sp', 'sp', -0xa0)
    a.sd('ra', 0x90, 'sp')
    a.sw('a3', 0x88, 'sp')
    for side, store in ((3.5, 0x60), (-3.5, 0x70)):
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
    a.beq('v0', 'zero', 'ml_out')
    a.move('a0', 'v0')
    a.addiu('a1', 'sp', 0x60)
    a.addiu('a2', 'sp', 0x70)
    a.lif('f12', 8.0)
    a.jal(WAYPOINT_CTOR)
    a.lw('a3', 0x88, 'sp')
    a.label('ml_out')
    a.ld('ra', 0x90, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0xa0)

    _gate_anim(a)

    # ---- OC: ShLevel::objectiveComplete(a0 level, a1 id, a2 player number), first test
    # (its prologue has run up to 0x1575f8; s0 is not saved yet: only a0-a2 are live)
    a.label('oc')
    a.addiu('v0', 'zero', TURBO_ID)
    a.beq('a1', 'v0', 'oc_turbo')
    a.addiu('v0', 'a1', -GATE_ID0)
    a.sltiu('v1', 'v0', MAX_GATES)
    a.bne('v1', 'zero', 'oc_gate')
    a.addiu('v0', 'zero', NATIVE_STEALTH_ID)
    a.beq('a1', 'v0', 'oc_native')
    a.nop()
    a.b('oc_back')
    a.nop()

    # turbo: full turbo + the whoosh
    a.label('oc_turbo')
    _frame_in(a)
    if DEBUG:                                         # tests: count the turbo triggers at DEBUG_AT
        a.li('v1', DEBUG_AT)
        a.lw('t0', 0, 'v1')
        a.addiu('t0', 't0', 1)
        a.sw('t0', 0, 'v1')
        a.sw('a2', 4, 'v1')
    _player(a, 's0', 'a0', 'a2')
    a.beq('s0', 'zero', 'oc_out')
    a.nop()
    a.lw('v1', 0xd04, 's0')
    a.bne('v1', 'zero', 'oc_out')
    a.nop()
    a.lif('f0', 1.5)
    a.swc1('f0', 0xc38, 's0')                         # full turbo
    _sound(a, 's0', 'ot_snd')
    if DEBUG:                                         # tests: sounds played at DEBUG_AT + 8
        a.li('v1', DEBUG_AT + 8)
        a.lw('t0', 0, 'v1')
        a.addiu('t0', 't0', 1)
        a.sw('t0', 0, 'v1')
    a.b('oc_out')
    a.nop()

    # gate (id GATE_ID0 + k): stealth for the player who drove through, as KW2 does it
    # (0x150bc8-0x150ce0) but per player and for gates[k]'s time
    a.label('oc_gate')
    _frame_in(a)
    a.move('s2', 'a0')
    a.move('s1', 'a2')
    a.addiu('v0', 'a1', -GATE_ID0)
    a.sll('t0', 'v0', 2)
    a.sll('t1', 'v0', 3)
    a.addu('t0', 't0', 't1')
    a.li('t1', 'gates')
    a.addu('t0', 't0', 't1')
    a.lwc1('f1', 8, 't0')
    a.mtc1('zero', 'f2')
    a.c_lt_s('f2', 'f1')
    a.nop()
    a.bc1t('og_dur')
    a.nop()
    a.lif('f1', DEFAULT_SECONDS)
    a.label('og_dur')
    a.swc1('f1', 0x18, 'sp')
    _player(a, 's0', 's2', 's1')
    a.beq('s0', 'zero', 'oc_out')
    a.nop()
    if DEBUG:
        a.li('v1', DEBUG_AT + 12)
        a.lw('t0', 0, 'v1')
        a.addiu('t0', 't0', 1)
        a.sw('t0', 0, 'v1')
    a.li('v0', GGAME)
    a.jal(GET_ELAPSED)
    a.lw('a0', 0, 'v0')
    a.lwc1('f1', 0x18, 'sp')
    a.add_s('f0', 'f0', 'f1')
    a.swc1('f0', 0x18, 'sp')                          # when it ends
    _slot(a, 't0', 'ends', 's1')
    a.lw('v1', 0, 't0')
    a.bne('v1', 'zero', 'og_set')                     # already hidden: only the time changes
    a.nop()
    a.lui('v1', 1)                                    # off the enemies' list of targets
    a.ori('v1', 'v1', 0x2e58)
    a.addu('a2', 's2', 'v1')
    a.lw('v1', 4, 'a2')
    a.lw('a0', 0, 'a2')
    a.addiu('v1', 'v1', -1)
    a.label('og_find')
    a.slt('t2', 'v1', 'zero')
    a.bne('t2', 'zero', 'og_set')                     # not in it
    a.nop()
    a.sll('t2', 'v1', 2)
    a.addu('t2', 't2', 'a0')
    a.lw('t3', 0, 't2')
    a.beq('t3', 's0', 'og_found')
    a.nop()
    a.b('og_find')
    a.addiu('v1', 'v1', -1)
    a.label('og_found')
    a.lw('v0', 4, 'a2')
    a.addiu('v0', 'v0', -1)
    a.sll('t3', 'v0', 2)
    a.addu('t3', 't3', 'a0')
    a.lw('t3', 0, 't3')
    a.sw('t3', 0, 't2')                               # the last one in its place
    a.sw('v0', 4, 'a2')
    _slot(a, 't0', 'removed', 's1')
    a.addiu('v0', 'zero', 1)
    a.sw('v0', 0, 't0')
    a.label('og_set')
    _slot(a, 't0', 'ends', 's1')
    a.lwc1('f0', 0x18, 'sp')
    a.swc1('f0', 0, 't0')
    _slot(a, 't0', 'hud', 's1')                       # the countdown, when the level's timer is free
    a.lw('v1', 0, 't0')
    a.bne('v1', 'zero', 'og_hud')
    a.lui('v0', 1)
    a.addu('v0', 's2', 'v0')
    a.lw('v1', LEVEL_TIMER, 'v0')
    a.bne('v1', 'zero', 'og_snd')
    a.nop()
    a.addiu('v1', 'zero', 1)
    a.sw('v1', 0, 't0')
    a.label('og_hud')
    a.lui('v0', 1)
    a.addu('v0', 's2', 'v0')
    a.lwc1('f0', 0x18, 'sp')
    a.swc1('f0', LEVEL_TIMER, 'v0')
    a.label('og_snd')
    _sound(a, 's0', 'og_snd2')
    a.sw('zero', 0xd60, 's0')                         # the car fades out (ShPlayer::updateStealth)
    a.b('oc_out')
    a.nop()

    # id 65 in KW2 / VE2 / MID story: the level's own stealth; a time set in the Studio for the
    # gate nearest the player replaces the level's, on the next ShLevel::update
    a.label('oc_native')
    a.li('v0', GGAME)
    a.lw('v0', 0, 'v0')
    a.lw('v0', 0x10, 'v0')
    a.andi('v0', 'v0', 0xf00)
    a.bne('v0', 'zero', 'oc_back')
    a.li('v0', SEL_LEVEL)
    a.lw('v1', 0, 'v0')
    for n in GATE_OWN_LEVELS:
        a.addiu('v0', 'zero', n)
        a.beq('v1', 'v0', 'on_go')
        a.nop()
    a.b('oc_back')
    a.nop()
    a.label('on_go')
    _frame_in(a)
    a.lui('v0', 1)
    a.addu('v0', 'a0', 'v0')
    a.lw('s0', 0x2304, 'v0')                          # the level does it for player 1
    a.beq('s0', 'zero', 'oc_out')
    a.nop()
    a.lw('v0', 0xc8, 's0')
    a.lh('a1', 0x80, 'v0')
    a.lw('v0', 0x84, 'v0')
    a.move('a0', 'sp')
    a.jalr('v0')
    a.addu('a1', 's0', 'a1')
    a.lwc1('f4', 0, 'sp')
    a.lwc1('f5', 4, 'sp')
    a.lif('f8', 16384.0)                              # nearest gate within 128 units
    a.move('t5', 'zero')                              # its record (0: none)
    a.li('t3', 'gcount')
    a.lw('t4', 0, 't3')
    a.li('t3', 'gates')
    a.label('on_l')
    a.beq('t4', 'zero', 'on_d')
    a.nop()
    a.lwc1('f6', 0, 't3')
    a.sub_s('f6', 'f4', 'f6')
    a.mul_s('f6', 'f6', 'f6')
    a.lwc1('f7', 4, 't3')
    a.sub_s('f7', 'f5', 'f7')
    a.mul_s('f7', 'f7', 'f7')
    a.add_s('f6', 'f6', 'f7')
    a.c_lt_s('f6', 'f8')
    a.nop()
    a.bc1f('on_n')
    a.nop()
    a.mov_s('f8', 'f6')
    a.move('t5', 't3')
    a.label('on_n')
    a.addiu('t3', 't3', 12)
    a.b('on_l')
    a.addiu('t4', 't4', -1)
    a.label('on_d')
    a.beq('t5', 'zero', 'oc_out')
    a.nop()
    a.lwc1('f1', 8, 't5')
    a.mtc1('zero', 'f2')
    a.c_lt_s('f2', 'f1')
    a.nop()
    a.bc1f('oc_out')                                  # no time set: the level's own
    a.nop()
    a.li('t0', 'pend_dur')
    a.swc1('f1', 0, 't0')
    a.li('t0', 'pend_on')
    a.addiu('v0', 'zero', 1)
    a.sw('v0', 0, 't0')

    a.label('oc_out')
    _frame_out(a)
    a.label('oc_back')
    a.addiu('v0', 'a1', -0x64)                        # the two instructions the jump replaced
    a.j(OC_BACK)
    a.sltiu('v0', 'v0', 0x1e)

    # ---- UPD: ShLevel::update (a0 level), every frame: the Studio's time for a level's own
    # stealth; our stealth ending (back on the enemies' list, the car fades in, as KW2's update
    # does at 0x150638-0x1506a4) and its countdown (0x1506a8-0x1506f4)
    a.label('upd')
    a.addiu('sp', 'sp', -0x70)
    a.sd('ra', 0x60, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 'a3', 's0', 's1', 's2')):
        a.sd(r, 0x28 + 8 * i, 'sp')
    a.swc1('f12', 0x10, 'sp')
    a.swc1('f13', 0x14, 'sp')
    a.swc1('f14', 0x18, 'sp')
    a.swc1('f15', 0x1c, 'sp')
    a.move('s2', 'a0')
    a.li('v0', 'pend_on')
    a.lw('v1', 0, 'v0')
    a.bne('v1', 'zero', 'u_go')
    a.li('v0', 'ends')
    a.lw('v1', 0, 'v0')
    a.bne('v1', 'zero', 'u_go')
    a.nop()
    a.lw('v1', 4, 'v0')
    a.beq('v1', 'zero', 'u_out')
    a.nop()
    a.label('u_go')
    a.li('v0', GGAME)
    a.jal(GET_ELAPSED)
    a.lw('a0', 0, 'v0')
    a.swc1('f0', 0x20, 'sp')                          # now
    a.li('v0', 'pend_on')
    a.lw('v1', 0, 'v0')
    a.beq('v1', 'zero', 'u_players')
    a.nop()
    a.sw('zero', 0, 'v0')
    a.lui('v0', 1)
    a.addu('v0', 's2', 'v0')
    a.lw('v1', LEVEL_TIMER, 'v0')
    a.beq('v1', 'zero', 'u_players')                  # the level did not start its stealth
    a.nop()
    a.li('t0', 'pend_dur')
    a.lwc1('f1', 0, 't0')
    a.lwc1('f0', 0x20, 'sp')
    a.add_s('f0', 'f0', 'f1')
    a.swc1('f0', LEVEL_TIMER, 'v0')
    a.label('u_players')
    a.move('s1', 'zero')
    a.label('u_loop')
    a.slti('v0', 's1', 2)
    a.beq('v0', 'zero', 'u_out')
    a.nop()
    _slot(a, 't0', 'ends', 's1')
    a.lw('v1', 0, 't0')
    a.beq('v1', 'zero', 'u_next')
    a.nop()
    a.lwc1('f1', 0, 't0')
    a.lwc1('f0', 0x20, 'sp')
    a.c_lt_s('f1', 'f0')
    a.nop()
    a.bc1t('u_end')
    a.nop()
    _slot(a, 't0', 'hud', 's1')                       # still hidden: the countdown text
    a.lw('v1', 0, 't0')
    a.beq('v1', 'zero', 'u_next')
    a.nop()
    a.sub_s('f1', 'f1', 'f0')
    a.cvt_w_s('f1', 'f1')
    a.mfc1('a3', 'f1')
    a.li('v0', GLANG)
    a.lw('v0', 0, 'v0')
    a.sll('v0', 'v0', 2)
    a.li('v1', STEALTH_TEXT)
    a.addu('v0', 'v0', 'v1')
    a.lw('a2', 0, 'v0')
    a.li('a0', OBJ_MESSAGE)
    a.li('a1', COUNT_FORMAT)
    a.jal(SPRINTF)
    a.nop()
    a.b('u_next')
    a.nop()
    a.label('u_end')                                  # time is up
    a.sw('zero', 0, 't0')
    _player(a, 's0', 's2', 's1')
    _slot(a, 't0', 'hud', 's1')
    a.lw('v1', 0, 't0')
    a.beq('v1', 'zero', 'u_rm')
    a.nop()
    a.sw('zero', 0, 't0')
    a.lui('v0', 1)
    a.addu('v0', 's2', 'v0')
    a.sw('zero', LEVEL_TIMER, 'v0')
    a.label('u_rm')
    _slot(a, 't0', 'removed', 's1')
    a.lw('v1', 0, 't0')
    a.beq('v1', 'zero', 'u_vis')
    a.nop()
    a.sw('zero', 0, 't0')
    a.beq('s0', 'zero', 'u_next')
    a.nop()
    a.lui('v1', 1)                                    # back on the enemies' list
    a.ori('v1', 'v1', 0x2e58)
    a.addu('v1', 's2', 'v1')
    a.sw('v1', 0, 'sp')
    a.lw('v0', 4, 'v1')
    a.lhu('t3', 8, 'v1')
    a.sll('t3', 't3', 2)
    a.slt('t3', 'v0', 't3')
    a.bne('t3', 'zero', 'u_app')
    a.nop()
    a.move('a0', 'v1')
    a.jal(INC_PHYS)
    a.addiu('a1', 'v0', 1)
    a.lw('v1', 0, 'sp')
    a.lw('v0', 4, 'v1')
    a.label('u_app')
    a.sll('t3', 'v0', 2)
    a.lw('t4', 0, 'v1')
    a.addu('t3', 't3', 't4')
    a.sw('s0', 0, 't3')
    a.addiu('v0', 'v0', 1)
    a.sw('v0', 4, 'v1')
    a.label('u_vis')
    a.beq('s0', 'zero', 'u_next')
    a.nop()
    a.addiu('v0', 'zero', 1)
    a.sw('v0', 0xd60, 's0')                           # the car fades back in
    a.label('u_next')
    a.b('u_loop')
    a.addiu('s1', 's1', 1)
    a.label('u_out')
    a.ld('ra', 0x60, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 'a3', 's0', 's1', 's2')):
        a.ld(r, 0x28 + 8 * i, 'sp')
    a.lwc1('f12', 0x10, 'sp')
    a.lwc1('f13', 0x14, 'sp')
    a.lwc1('f14', 0x18, 'sp')
    a.lwc1('f15', 0x1c, 'sp')
    a.addiu('sp', 'sp', 0x70)
    a.addiu('sp', 'sp', -0x120)                       # the two instructions the jump replaced
    a.j(UPD_BACK)
    a.sd('ra', 0x100, 'sp')

    # ---- data
    a.label('wave')                                   # the whoosh (this level's)
    a.word(0)
    a.label('gcount')
    a.word(0)
    a.label('ends')                                   # per player: when the stealth ends (0: not hidden)
    a.word(0)
    a.word(0)
    a.label('removed')                                # per player: taken off the enemies' list
    a.word(0)
    a.word(0)
    a.label('hud')                                    # per player: owns the level's countdown timer
    a.word(0)
    a.word(0)
    a.label('pend_on')
    a.word(0)
    a.label('pend_dur')
    a.word(0)
    a.label('gates')                                  # this level's gate choppers: x, y, seconds
    for _ in range(MAX_GATES * 3):
        a.word(0)
    a.label('tbl_n')                                  # the Studio's stealth times: x, y, seconds
    a.word(len(table))
    for x, y, s in table:
        for v in (x, y, s):
            a.word(struct.unpack('<I', struct.pack('<f', float(v)))[0])
    code = a.assemble()
    assert len(code) <= CAVE_SIZE, len(code)
    return code, dict(a.labels)


def _frame_in(a):
    a.addiu('sp', 'sp', -0x60)
    a.sd('ra', 0x50, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 's0', 's1', 's2')):
        a.sd(r, 0x20 + 8 * i, 'sp')


def _frame_out(a):
    a.ld('ra', 0x50, 'sp')
    for i, r in enumerate(('a0', 'a1', 'a2', 's0', 's1', 's2')):
        a.ld(r, 0x20 + 8 * i, 'sp')
    a.addiu('sp', 'sp', 0x60)


def _gate_anim(a):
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
    o = hitpoints.v2o(orig, UPD_SITE)
    if struct.unpack_from('<2I', orig, o) != UPD_WORDS:
        raise ValueError('IES choppers: unexpected words at ShLevel::update')
    for s, va in ((b'%s %d\n\0', COUNT_FORMAT), (b'FX_AMB_Invisible2.vag\0', TURBO_WAVE),
                  (b'IES_chopper_turbo.vk\0', TURBO_MODEL), (b'IES_chopper_gate.vk\0', GATE_MODEL),
                  (b'attack_helicopter.vkanim\0', HELI_ANIM), (b'../rom/ps2/data/vehicles/enemies\0', ENEMIES),
                  (b'../rom/ps2/data\0', DATA_ROOT)):
        o = hitpoints.v2o(orig, va)
        if orig[o:o + len(s)] != s:
            raise ValueError('IES choppers: model names not where expected')


MAX_TABLE = 200


def stealth_table(entries):
    """[(x, y, seconds)] for the patch: gates with a time set in the Studio."""
    out = []
    for x, y, sec in entries:
        try:
            sec = float(sec)
        except (TypeError, ValueError):
            continue
        if 0.5 <= sec <= 3600:
            out.append((float(x), float(y), sec))
    return out[:MAX_TABLE]


def needs_gate_times(objects_texts):
    return any('IES_chopper_gate' in t for t in objects_texts)


def patch(elf, orig, table=()):
    """table: stealth_table() entries."""
    check(orig)
    code, lab = _code(stealth_table(table))
    b = bytearray(elf)
    o = hitpoints.v2o(elf, CAVE)
    b[o:o + CAVE_SIZE] = code + bytes(CAVE_SIZE - len(code))
    struct.pack_into('<I', b, hitpoints.v2o(elf, INIT_SITE), (2 << 26) | (lab['init'] >> 2))
    struct.pack_into('<2I', b, hitpoints.v2o(elf, OC_SITE), (2 << 26) | (lab['oc'] >> 2), 0)
    struct.pack_into('<2I', b, hitpoints.v2o(elf, UPD_SITE), (2 << 26) | (lab['upd'] >> 2), 0)
    return bytes(b)
