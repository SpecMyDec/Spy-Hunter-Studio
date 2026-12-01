"""What the player drives in each level: which spy car, and other vehicles in three stages
(the start, after the first weapons van, after the second and later vans).

Spy cars. The game has two: the original G-6155 (interceptor.vk) and the upgraded type-2
car (interceptor2.vk, spycar_type2.rgb, spy2_wheel.vk, rear-gun animations ...).
ShInterceptor::load picks car 1 when ShGame::getNextLevel() < 7 and car 2 otherwise
(0x1452e4 jal getNextLevel; 0x1452ec slti v0, v0, 7); each level's props archive only holds
the car the game picks for it. Level number = position in project.LEVELS + 1 (PG1 = 1,
ShGame+0xb24).

Vehicles. The game's Trabant start (GE2: ShGermanLevel2::initPlayers sets gTrabant) puts
the player in a disguise car, loaded by ShInterceptor::load from vehicles/civilians/
trabant.vk + trabant_wheels_blur.vk and hung on the spy car's model group; physics, HUD
(hidden), camera and audio have a gTrabant mode, the spy car's parts are not updated, 10 hit
points; docking in a weapons van, ShPlayer::postUpdate clears gTrabant and shows the spy car.

The patch (data in ShBot::addMenu, code in ShMSetupState::addMenu - debug-menu builders the
release game never calls):
* CARPICK (ShInterceptor::load's getNextLevel call): the level's spy car (TABLE byte bits
  0-1: 0 the game's, 1, 2), and for a level with vehicles (STAGED bit + STAGES byte) sets
  gTrabant so the loader builds vehicle 1, reading the file names through PTR_MODEL /
  PTR_BLUR (the loader's five name loads, NAME_SITES, are redirected there), which then
  point at player.vk / player_wheels_blur.vk (the Trabant names otherwise: GE2 as shipped).
* LOADSWAP (ShPlayer::load's call of ShInterceptor::load; a0 = the spy car part, its own
  model = +0x300 = ShPlayer+0x740; the result becomes ShPlayer+0x20, the model shown):
  remembers vehicle 1, builds vehicle 2 (player2.vk) when a stage uses it - the same steps
  the loader takes for the Trabant (file paths, shLoadOrClone, wheels child, range switch,
  vtable 0x1e0 with the loader's 4th argument, flags at +0x90, child of the spy car part's
  group) - and shows the start stage's model (the spy car: gTrabant off).
* STAYCHK (the docking check, 0x1c40ec): in a level with stages the van moves on to the next
  stage (1st van: stage 1; 2nd and later: stage 2), swapping the model shown and gTrabant,
  and docks as usual; other levels behave as shipped.
STAGES byte: bits 0-1 start, 2-3 after the 1st van, 4-5 after the 2nd; 0 spy car, 1
vehicle 1, 2 vehicle 2.
"""
import struct

from . import hitpoints
from .mips import Asm, hi_lo

CAVE, CAVE_SIZE = 0x105e40, 368                  # ShBot::addMenu: data
CODE_CAVE, CODE_CAVE_SIZE = 0x197688, 11376      # ShMSetupState::addMenu: code
OLD_CODE_CAVE, OLD_CODE_SIZE = 0x159de0, 848     # ShLevel::addMenu: 1.6.3-1.7.1 code
CALL = 0x1452e4                                  # jal getNextLevel in ShInterceptor::load
GET_NEXT_LEVEL = 0x12f310
NAMES = {0: 'Game default', 1: 'G-6155 (original)', 2: 'Type-2 spy car'}

CAR_MODELS = {
    1: ('interceptor.vk', ['spy_wheel.vk', 'spybike_wheel.vk', 'spy_bike_pieces.vk'], 'mp_interceptor.vk'),
    2: ('interceptor2.vk', ['spy2_wheel.vk', 'spybike2_wheel.vk', 'spy_bike2_pieces.vk',
                            'spycar_left_rear_gun.vkAnim', 'spycar_left_rear_gun_cover.vkAnim',
                            'spycar_right_rear_gun.vkAnim', 'spycar_right_rear_gun_cover.vkAnim'], 'mp_interceptor2.vk'),
}
SOURCE_LEVEL = {1: 'PG1', 2: 'PG2'}

STAGED = 0x80                                    # TABLE bit: the level uses STAGES
LEGACY_VEHICLE, LEGACY_STAY, LEGACY_SWITCH = 0x10, 0x20, 0x40    # 1.6.1-1.7.1 bits
VEH_NAMES = (('player.vk', 'player_wheels_blur.vk'), ('player2.vk', 'player2_wheels_blur.vk'))

STAY_SITES = {0x1c40ec: '3500033c', 0x1c40f0: '4c61628c'}
LOAD_CALL, LOAD_FN = 0x1bbd60, 0x1450e0
# ShInterceptor::load, right after it hangs the Trabant-slot vehicle on its group: the call
# that restores the file paths (jal vkRemoveFilePath). ATTACH_IN builds vehicle 2 there,
# while the loader's paths are still set, so whatever the loader and ShPlayer::load do with
# the models afterwards covers it too (built after the load, it was never drawn).
ATTACH_SITE, ATTACH_SITE_WORD = 0x145b30, 'cafc090c'
G_TRABANT = 0x35614c
GAME = 0x356258
TRABANT_MODEL, TRABANT_BLUR = 0x3ddde8, 0x3dddf8
NAME_SITES = {0x145a04: ('3e00043c', 'lui a0'), 0x145a0c: ('e8dd8424', 'lw a0 model'),
              0x145a14: ('3e00103c', 'lui s0'), 0x145a18: ('f8dd0426', 'lw a0 blur'),
              0x145a38: ('f8dd0426', 'lw a0 blur')}

# what the loader calls to build the Trabant
VK_REMOVE_PATH, VK_ADD_PATH, SET_TEX_PATH = 0x27f328, 0x27f478, 0x2b6c80
SH_LOAD_OR_CLONE, FIND_MODEL, SH_FIND_GROUP, INIT_CLASS = 0x1287f8, 0x227188, 0x128748, 0x285c60
STR_DATA_PATH, STR_CIVILIANS, STR_EMPTY, STR_RANGESWITCH = 0x3ddb00, 0x3dddc0, 0x3dd4b8, 0x3dd490
RANGESWITCH_INIT, RANGESWITCH_TYPE = 0x22cc58, 0x393638

D = {'TABLE': CAVE, 'PTR_MODEL': CAVE + 0x10, 'PTR_BLUR': CAVE + 0x14, 'VEH1': CAVE + 0x18, 'VEH2': CAVE + 0x1c,
     'STR_MODEL': CAVE + 0x20, 'STR_BLUR': CAVE + 0x2c, 'STR_MODEL2': CAVE + 0x44, 'STR_BLUR2': CAVE + 0x50,
     'VAN_COUNT': CAVE + 0x68, 'A3SAVE': CAVE + 0x6c, 'STAGES': CAVE + 0x70, 'LAST_DOCK': CAVE + 0x84}
VK_GET_TIME = 0x27ed18
MAKE_BBOX = 0x1293a0                              # ShEntity::makeBBox(entity, group)
LOG_GAPS = False          # tests only
DOCK_GAP = 1.0           # seconds: the check runs on every frame of a docking without a break (logged: one gap per docking), so a 1 s gap = a new van; 15 s missed vans placed close together


def _data():
    b = bytearray(CAVE_SIZE)
    struct.pack_into('<II', b, 0x10, TRABANT_MODEL, TRABANT_BLUR)
    for off, txt in ((0x20, VEH_NAMES[0][0]), (0x2c, VEH_NAMES[0][1]), (0x44, VEH_NAMES[1][0]), (0x50, VEH_NAMES[1][1])):
        t = txt.encode() + b'\0'
        b[off:off + len(t)] = t
    return bytes(b)


def _code():
    """-> (data cave bytes, code cave bytes, labels)"""
    a = Asm(CODE_CAVE)

    def vcall(obj, slot, a1=None, a1_imm=None):
        """obj->(vtable slot)(a1): the game's virtual call pattern."""
        a.lw('v0', 4, obj)
        a.lh('a0', slot, 'v0')
        a.lw('v0', slot + 4, 'v0')
        a.addu('a0', obj, 'a0')
        a.jalr('v0')
        if a1 is not None:
            a.move('a1', a1)
        else:
            a.addiu('a1', 'zero', a1_imm or 0)

    def level_bytes(tab_reg, st_reg, tag):
        """tab_reg = TABLE byte, st_reg = STAGES byte of this level (0 past the table); uses t0, t9"""
        a.lui('t0', hi_lo(GAME)[0])
        a.lw('t0', hi_lo(GAME)[1], 't0')
        a.lw('t0', 0xb24, 't0')
        a.move(tab_reg, 'zero')
        a.move(st_reg, 'zero')
        a.slti('t9', 't0', 16)
        a.beq('t9', 'zero', tag)
        a.nop()
        a.li('t9', D['TABLE'])
        a.addu('t9', 't9', 't0')
        a.lbu(tab_reg, 0, 't9')
        a.lbu(st_reg, 0x70, 't9')
        a.andi('t9', tab_reg, STAGED)
        a.bne('t9', 'zero', tag)
        a.nop()
        a.move(st_reg, 'zero')
        a.label(tag)

    # ---------------------------------------------------------------- CARPICK
    a.label('CARPICK')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.jal(GET_NEXT_LEVEL)                    # a0 = the game (set in the call's delay slot)
    a.nop()
    a.ld('ra', 0, 'sp')
    a.addiu('sp', 'sp', 0x10)
    a.li('t3', CAVE)
    a.sw('zero', 0x1c, 't3')                 # vehicle 2: none until ATTACH_IN builds it
    a.li('t4', TRABANT_MODEL)                # the disguise files: the Trabant unless chosen
    a.sw('t4', 0x10, 't3')
    a.li('t4', TRABANT_BLUR)
    a.sw('t4', 0x14, 't3')
    a.slti('t0', 'v0', 16)
    a.beq('t0', 'zero', 'ret')
    a.nop()
    a.addu('t2', 't3', 'v0')
    a.lbu('t1', 0, 't2')                     # TABLE byte
    a.lbu('t2', 0x70, 't2')                  # STAGES byte
    a.andi('t0', 't1', STAGED)
    a.beq('t0', 'zero', 'car')
    a.nop()
    a.beq('t2', 'zero', 'car')               # every stage the spy car
    a.nop()
    a.li('t4', D['STR_MODEL'])               # load vehicle 1
    a.sw('t4', 0x10, 't3')
    a.li('t4', D['STR_BLUR'])
    a.sw('t4', 0x14, 't3')
    a.addiu('t4', 'zero', 1)
    a.lui('t5', hi_lo(G_TRABANT)[0])
    a.sw('t4', hi_lo(G_TRABANT)[1], 't5')
    a.label('car')
    a.andi('t1', 't1', 3)
    a.beq('t1', 'zero', 'ret')
    a.addiu('t2', 'zero', 1)
    a.beq('t1', 't2', 'ret')
    a.move('v0', 'zero')
    a.addiu('v0', 'zero', 7)
    a.label('ret')
    a.jr('ra')
    a.nop()

    # ---------------------------------------------------------------- LOADSWAP
    a.label('LOADSWAP')
    a.addiu('sp', 'sp', -0x50)
    a.sd('ra', 0, 'sp')
    a.sd('s1', 0x10, 'sp')
    a.sd('s2', 0x20, 'sp')
    a.sd('s3', 0x30, 'sp')
    a.move('s1', 'a0')                       # the spy car part
    a.li('t0', D['A3SAVE'])
    a.sw('a3', 0, 't0')                      # the loader's 4th argument (for vtable 0x1e0)
    a.jal(LOAD_FN)
    a.nop()
    a.sw('v0', 0x40, 'sp')                   # the model it made
    level_bytes('t1', 's3', 'lb1')
    a.beq('s3', 'zero', 'ldone')             # no vehicles here
    a.nop()
    a.li('t1', D['VEH1'])
    a.lw('t2', 0x40, 'sp')
    a.sw('t2', 0, 't1')                      # vehicle 1 = what the loader built
    a.li('t1', D['VAN_COUNT'])
    a.sw('zero', 0, 't1')
    a.li('t1', D['LAST_DOCK'])
    a.sw('zero', 0, 't1')
    a.andi('t2', 's3', 3)                    # the start stage
    a.bne('t2', 'zero', 'ldone')             # a vehicle start: vehicle 1 as loaded
    a.nop()
    a.lw('s2', 0x40, 'sp')                   # start in the spy car: hide vehicle 1 ...
    vcall('s2', 0x60, a1_imm=0)
    a.lw('s2', 0x300, 's1')                  # ... show the spy car
    vcall('s2', 0x60, a1_imm=1)
    a.lui('t0', hi_lo(G_TRABANT)[0])
    a.sw('zero', hi_lo(G_TRABANT)[1], 't0')  # disguise mode off
    a.lw('t0', 0x300, 's1')
    a.sw('t0', 0x40, 'sp')                   # the spy car is the model shown
    a.label('ldone')
    a.lw('v0', 0x40, 'sp')
    a.ld('ra', 0, 'sp')
    a.ld('s1', 0x10, 'sp')
    a.ld('s2', 0x20, 'sp')
    a.ld('s3', 0x30, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x50)

    # ---------------------------------------------------------------- ATTACH_IN
    # ShInterceptor::load's jal vkRemoveFilePath(a0) after the Trabant-slot vehicle: build
    # vehicle 2 like it (the loader's paths still set; s6 = the spy car part; the loader's
    # 4th argument at 0xc4 of its frame = our sp on entry), then do the call
    a.label('ATTACH_IN')
    a.lw('t0', 0xc4, 'sp')
    a.addiu('sp', 'sp', -0x50)
    a.sd('ra', 0, 'sp')
    a.sd('s2', 0x10, 'sp')
    a.sd('s3', 0x20, 'sp')
    a.sw('a0', 0x30, 'sp')
    a.sw('t0', 0x34, 'sp')
    level_bytes('t1', 's3', 'lb3')
    a.andi('t2', 's3', 0x2a)                 # a stage uses vehicle 2 (a field == 2)?
    a.beq('t2', 'zero', 'a2done')
    a.nop()
    a.li('a0', D['STR_MODEL2'])
    a.jal(SH_LOAD_OR_CLONE)
    a.nop()
    a.beq('v0', 'zero', 'a2done')
    a.move('s2', 'v0')                       # vehicle 2
    a.li('a0', D['STR_BLUR2'])
    a.move('a1', 'zero')
    a.jal(FIND_MODEL)
    a.move('a2', 'zero')
    a.bne('v0', 'zero', 'a2wheel')
    a.move('s3', 'v0')
    a.li('a0', D['STR_BLUR2'])
    a.jal(SH_LOAD_OR_CLONE)
    a.nop()
    a.move('s3', 'v0')
    a.label('a2wheel')
    vcall('s2', 0x128, a1='s3')              # the wheels as a child
    a.lui('t0', hi_lo(RANGESWITCH_TYPE)[0])
    a.lw('a1', hi_lo(RANGESWITCH_TYPE)[1], 't0')
    a.jal(SH_FIND_GROUP)
    a.move('a0', 's2')
    a.beq('v0', 'zero', 'a2nors')
    a.move('s3', 'v0')
    a.lw('v0', 4, 's3')                      # range switch: the last level, as the loader
    a.lh('a0', 0x178, 'v0')
    a.lw('v0', 0x17c, 'v0')
    a.jalr('v0')
    a.addu('a0', 's3', 'a0')
    a.addiu('t1', 'v0', -1)
    a.lw('v1', 4, 's3')
    a.lh('a0', 0x1f0, 'v1')
    a.lw('v1', 0x1f4, 'v1')
    a.addu('a0', 's3', 'a0')
    a.jalr('v1')
    a.move('a1', 't1')
    a.label('a2nors')
    a.lw('t1', 0x34, 'sp')
    vcall('s2', 0x1e0, a1='t1')
    vcall('s2', 0x60, a1_imm=1)
    a.lw('v1', 0x90, 's2')                   # the loader's flag bits
    a.andi('v1', 'v1', 0x3ff)
    a.ori('v1', 'v1', 1)
    a.ld('v0', 0x90, 's2')
    a.addiu('a0', 'zero', -0x400)
    a.and_('v0', 'v0', 'a0')
    a.or_('v0', 'v1', 'v0')
    a.sd('v0', 0x90, 's2')
    a.lw('s3', 8, 's6')                      # the spy car part's group: add vehicle 2
    vcall('s3', 0x128, a1='s2')
    vcall('s2', 0x60, a1_imm=0)              # hidden until its stage
    a.li('t0', D['VEH2'])
    a.sw('s2', 0, 't0')
    a.label('a2done')
    a.lw('a0', 0x30, 'sp')
    a.ld('ra', 0, 'sp')
    a.ld('s2', 0x10, 'sp')
    a.ld('s3', 0x20, 'sp')
    a.j(VK_REMOVE_PATH)                      # what the loader called here
    a.addiu('sp', 'sp', 0x50)

    # ---------------------------------------------------------------- STAYCHK
    # docking in a van (s4 = the player): returns v1 = 0x350000 and v0 = "switch to the
    # spy car the game's way" (gTrabant as shipped, 0 in a level with stages)
    a.label('STAYCHK')
    a.addiu('sp', 'sp', -0x40)
    a.sd('ra', 0, 'sp')
    a.sd('s2', 0x10, 'sp')
    a.sd('s3', 0x20, 'sp')
    level_bytes('t1', 's3', 'lb2')
    a.bne('s3', 'zero', 'staged')
    a.nop()
    a.lui('v1', hi_lo(G_TRABANT)[0])         # no stages: as shipped
    a.b('sout')
    a.lw('v0', hi_lo(G_TRABANT)[1], 'v1')
    a.label('staged')
    # the check runs on every frame spent docked: only a docking that starts DOCK_GAP
    # seconds after the last docking frame is a new van
    a.jal(VK_GET_TIME)
    a.nop()
    a.li('t1', D['LAST_DOCK'])
    a.lwc1('f1', 0, 't1')
    a.swc1('f0', 0, 't1')
    a.sub_s('f2', 'f0', 'f1')
    if LOG_GAPS:                             # tests: gaps over 0.1 s -> CAVE+0x90.. (count at +0x8c)
        a.lif('f3', 0.125)
        a.c_lt_s('f2', 'f3')
        a.bc1t('nolog')
        a.nop()
        a.li('t1', CAVE + 0x8c)
        a.lw('t2', 0, 't1')
        a.slti('t3', 't2', 16)
        a.beq('t3', 'zero', 'nolog')
        a.sll('t3', 't2', 2)
        a.addu('t3', 't1', 't3')
        a.swc1('f2', 4, 't3')
        a.addiu('t2', 't2', 1)
        a.sw('t2', 0, 't1')
        a.label('nolog')
    a.lif('f3', DOCK_GAP)
    a.c_lt_s('f2', 'f3')
    a.bc1t('sdock')                          # the same docking: nothing new
    a.nop()
    a.li('t1', D['VAN_COUNT'])               # 1st van: stage 1; 2nd and later: stage 2
    a.lw('t2', 0, 't1')
    a.slti('t3', 't2', 2)
    a.beq('t3', 'zero', 'cnt')
    a.nop()
    a.addiu('t2', 't2', 1)
    a.sw('t2', 0, 't1')
    a.label('cnt')
    a.sll('t3', 't2', 1)                     # field shift = 2 * stage
    a.srlv('t4', 's3', 't3')
    a.andi('t4', 't4', 3)                    # 0 spy, 1 vehicle 1, 2 vehicle 2
    a.bne('t4', 'zero', 'tveh')
    a.nop()
    a.b('tgot')
    a.lw('s2', 0x740, 's4')                  # the spy car
    a.label('tveh')
    a.li('t1', D['VEH1'])
    a.sll('t5', 't4', 2)
    a.addu('t1', 't1', 't5')
    a.lw('s2', -4, 't1')                     # VEH1 / VEH2
    a.label('tgot')
    a.beq('s2', 'zero', 'sdock')             # not built: leave as is
    a.sw('t4', 0x30, 'sp')
    a.lw('t0', 0x20, 's4')
    a.beq('t0', 's2', 'smode')               # already shown
    a.nop()
    a.lw('t0', 0x20, 's4')
    vcall('t0', 0x60, a1_imm=0)              # hide the current model
    a.sw('s2', 0x20, 's4')
    vcall('s2', 0x60, a1_imm=1)              # show the stage's model
    # as the game's own swap: the entity's model (its vtable at +0xc8, slot 0x40), then
    # its bounding box; without this a model the player was not loaded with is never drawn
    a.lw('v0', 0xc8, 's4')
    a.lh('a0', 0x40, 'v0')
    a.lw('v0', 0x44, 'v0')
    a.addu('a0', 's4', 'a0')
    a.jalr('v0')
    a.move('a1', 's2')
    a.move('a0', 's4')
    a.jal(MAKE_BBOX)
    a.move('a1', 's2')
    a.label('smode')
    a.lw('t4', 0x30, 'sp')
    a.sltu('t4', 'zero', 't4')               # a vehicle = disguise mode
    a.lui('v1', hi_lo(G_TRABANT)[0])
    a.sw('t4', hi_lo(G_TRABANT)[1], 'v1')
    a.label('sdock')
    a.move('v0', 'zero')                     # dock as usual
    a.label('sout')
    a.lui('v1', hi_lo(G_TRABANT)[0])
    a.ld('ra', 0, 'sp')
    a.ld('s2', 0x10, 'sp')
    a.ld('s3', 0x20, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x40)

    code = a.assemble()
    assert len(code) <= CODE_CAVE_SIZE - 0x800, len(code)      # the last 2 KB: objectives.py
    labels = dict(a.labels)
    labels.update(D)
    return _data(), code + bytes(CODE_CAVE_SIZE - len(code)), labels


def _name_words(labels):
    hm, lm = hi_lo(labels['PTR_MODEL'])
    hb, lb = hi_lo(labels['PTR_BLUR'])
    A0, S0 = 4, 16
    return {0x145a04: (0x0f << 26) | (A0 << 16) | hm,
            0x145a0c: (0x23 << 26) | (A0 << 21) | (A0 << 16) | (lm & 0xffff),
            0x145a14: (0x0f << 26) | (S0 << 16) | hb,
            0x145a18: (0x23 << 26) | (S0 << 21) | (A0 << 16) | (lb & 0xffff),
            0x145a38: (0x23 << 26) | (S0 << 21) | (A0 << 16) | (lb & 0xffff)}


def is_patched(elf):
    o = hitpoints.v2o(elf, CALL)
    return struct.unpack_from('<I', elf, o)[0] != (3 << 26) | (GET_NEXT_LEVEL >> 2)


def _call_target(elf):
    return (struct.unpack_from('<I', elf, hitpoints.v2o(elf, CALL))[0] & 0x3ffffff) << 2


def _current(elf, labels):
    if not (is_patched(elf) and _call_target(elf) == labels['CARPICK']):
        return False
    w = struct.unpack_from('<I', elf, hitpoints.v2o(elf, ATTACH_SITE))[0]
    return w == (3 << 26) | (labels['ATTACH_IN'] >> 2)


def get(elf, level_no):
    """TABLE byte: spy car (bits 0-1) | STAGED (older patches: their own bits)."""
    if not is_patched(elf):
        return 0
    if _call_target(elf) == CAVE:            # 1.6.0: its table sat elsewhere
        return 0
    return elf[hitpoints.v2o(elf, CAVE) + level_no]


def stages(elf, level_no):
    """(start, after van 1, after van 2): 0 spy car, 1 vehicle 1, 2 vehicle 2."""
    t = get(elf, level_no)
    if is_patched(elf) and not _current(elf, _code()[2]):
        sb = _legacy_stages(t) if _call_target(elf) != CAVE else 0     # an older patch's bits
    elif not t & STAGED:
        return (0, 0, 0)
    else:
        sb = elf[hitpoints.v2o(elf, CAVE) + 0x70 + level_no]
    return (sb & 3, (sb >> 2) & 3, (sb >> 4) & 3)


def choices(elf):
    return [get(elf, n) for n in range(16)]


def _legacy_stages(t):
    """A 1.6.1-1.7.1 TABLE byte -> STAGES byte."""
    if t & LEGACY_SWITCH:
        return 0 | (1 << 2) | (1 << 4)
    if t & LEGACY_VEHICLE:
        return (1 | (1 << 2) | (1 << 4)) if t & LEGACY_STAY else 1
    return 0


def set_level(elf, orig, level_no, car, stage=(0, 0, 0)):
    """The program with this level's spy car (0/1/2) and stages set; patched in on first
    use (older layouts converted), taken out again when every level is back to the game's."""
    assert 0 <= level_no < 16 and car in (0, 1, 2) and len(stage) == 3 and all(s in (0, 1, 2) for s in stage)
    b = bytearray(elf)
    data, code, labels = _code()
    oc = hitpoints.v2o(elf, CALL)
    t = hitpoints.v2o(elf, CAVE)
    if not _current(elf, labels):
        tables, st = [0] * 16, [0] * 16
        if is_patched(elf):
            target = _call_target(elf)
            if target != CAVE:               # 1.6.1+: TABLE at the start of the data cave
                for n in range(1, 16):
                    x = elf[t + n]
                    tables[n] = x & 3 if (x & 3) != 3 else 0
                    s = _legacy_stages(x)
                    if s:
                        tables[n] |= STAGED
                        st[n] = s
        elif struct.unpack_from('<I', b, oc)[0] != (3 << 26) | (GET_NEXT_LEVEL >> 2):
            raise ValueError('The game program is not the expected version')
        for va, hexw in [(k, v[0]) for k, v in NAME_SITES.items()] + list(STAY_SITES.items()):
            o = hitpoints.v2o(elf, va)
            if bytes(orig[o:o + 4]).hex() != hexw:
                raise ValueError('The game program is not the expected version')
        ol = hitpoints.v2o(elf, LOAD_CALL)
        if bytes(orig[ol:ol + 4]) != struct.pack('<I', (3 << 26) | (LOAD_FN >> 2)):
            raise ValueError('The game program is not the expected version (player load call differs)')
        o = hitpoints.v2o(elf, OLD_CODE_CAVE)        # an older patch's code: back to the original
        b[o:o + OLD_CODE_SIZE] = orig[o:o + OLD_CODE_SIZE]
        b[t:t + CAVE_SIZE] = data
        o = hitpoints.v2o(elf, CODE_CAVE)
        b[o:o + CODE_CAVE_SIZE] = code
        struct.pack_into('<I', b, oc, (3 << 26) | (labels['CARPICK'] >> 2))
        for va, w in _name_words(labels).items():
            struct.pack_into('<I', b, hitpoints.v2o(elf, va), w)
        struct.pack_into('<I', b, hitpoints.v2o(elf, 0x1c40ec), (3 << 26) | (labels['STAYCHK'] >> 2))
        struct.pack_into('<I', b, hitpoints.v2o(elf, 0x1c40f0), 0)
        struct.pack_into('<I', b, ol, (3 << 26) | (labels['LOADSWAP'] >> 2))
        oa = hitpoints.v2o(elf, ATTACH_SITE)
        if bytes(orig[oa:oa + 4]).hex() != ATTACH_SITE_WORD:
            raise ValueError('The game program is not the expected version (loader path call differs)')
        struct.pack_into('<I', b, oa, (3 << 26) | (labels['ATTACH_IN'] >> 2))
        b[t:t + 16] = bytes(tables)
        b[t + 0x70:t + 0x80] = bytes(st)
    sb = stage[0] | (stage[1] << 2) | (stage[2] << 4)
    b[t + level_no] = car | (STAGED if sb else 0)
    b[t + 0x70 + level_no] = sb
    if not any(b[t:t + 16]):
        return restore(bytes(b), orig)
    return bytes(b)


def restore(elf, orig):
    b = bytearray(elf)
    for va, n in [(CAVE, CAVE_SIZE), (CODE_CAVE, CODE_CAVE_SIZE), (OLD_CODE_CAVE, OLD_CODE_SIZE), (CALL, 4),
                  (LOAD_CALL, 4), (ATTACH_SITE, 4)] + [(x, 4) for x in NAME_SITES] + [(x, 4) for x in STAY_SITES]:
        o = hitpoints.v2o(elf, va)
        b[o:o + n] = orig[o:o + n]
    return bytes(b)


def effective(level_no, car):
    """Which spy car the level ends up with (1 or 2)."""
    car &= 3
    if car:
        return car
    return 1 if level_no < 7 else 2
