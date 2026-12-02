"""Debug mod for the game program: no-clip, free camera, freeze time and freeze camera,
toggled in game with the d-pad (which the game does not use while driving).

    D-pad Up     no-clip: the car flies through everything. Left stick up/down = forward/
                 back, left stick left/right = turn, R1/L1 = up/down, hold Square = fast
    D-pad Down   free camera: the camera leaves the car. Left stick = move, right stick =
                 look, R1/L1 = up/down, hold Square = fast. The car gets no input meanwhile
    D-pad Left   freeze time: the world stops (traffic, enemies, their shots, targets,
                 effects, mission scripts); the player's car and camera keep going
    D-pad Right  freeze camera: the camera stays where it is while the car drives on
    R3           uncapped framerate: no frame limiter and no wait for vertical sync (the
                 game moves by measured frame time, so it still plays at the right speed);
                 toggled when R3 is let go, unless a d-pad button was pressed while it was
                 held (R3 is also the modifier for the second layer below)
    R3 + Up      draw distance x2: the level's cull radius, the camera's fog range and its
                 far clip doubled (and doubled again when the game changes them), the sky
                 dome scaled x2 to match. (L3 was used first, but the game uses L3.)
                 While R3 is held the d-pad does not toggle its own mods.

A new level starts with the d-pad toggles off; uncapped framerate stays until R3 again.
Each toggle shows what changed ("FREEZE TIME ON" ...) at the top right for 2 seconds.

How it hooks in (SLUS_200.56, symbols kept by the game):
* ShPlayLevelState::update calls the level's update through its vtable (0x1ab048..0x1ab060);
  those 7 instructions become  move a0,s0; jal FRAME.  FRAME reads the d-pad (ShController
  flags: Left +0x40, Right +0x44, Up +0x48, Down +0x4c; last frame's 0x40 bytes further),
  then calls the level update, then places the free camera (matrix at ShCamera+0x130,
  then setMatricies; the camera = ShPlayer+0xc48).
* Freeze time filters calls inside the level update (FREEZE_SITES): the entity update loop
  (ShLevel::update 0x155edc, every entity's update(dt)) and the post-update loop
  (ShLevel::postUpdateEntities 0x1562cc, where the player's postUpdate moves the camera):
  only the player passes; the physics step (vkDyn::Update 0x2169e4 / 0x216a50, every
  dynamic body): only the player's car passes; targets, craters, breakables and effects
  are skipped.
* The camera follows the car in ShPlayer::postUpdate unless ShGame+0x38 is set (only the
  level-start flyover sets it); the mod sets it while the camera is frozen or free.
* No-clip: ShSpyMotion's vtable entry for update (0x446624) points at NOCLIP, which skips
  the physics of the player's car while no-clip is on (else jumps to the original). The
  mod keeps its own position and heading for the car; FRAME moves them by the stick and
  puts the car there (ShMotion::reset, setSpeed 0) before the level update and again after
  it, so whatever collision pushed the car in between is undone before it is drawn.
* Freeze time also stops the mission clock without stopping the game's timer (the main
  loop takes the frame time ShGame+0x18 from it, and the camera's swivel needs that):
  ShGame::getElapsedTime (0x12f7d0) jumps to GE_WRAP, which returns the timer minus the
  time spent frozen (held still while frozen) to everything (mission clock, objectives,
  enemy timers); the main loop's two frame-time calls (0x12f474, 0x12f488) call GE_RAW
  (the original) and ShGame::resetTimer's call (0x12f844) calls GE_RESET (frozen total 0).
* Uncapped framerate: vkWindow::endDraw busy-waits until vkWindow+0xc milliseconds have
  passed since the last frame, then waits for vsync if vkWindow+8 has bit 0x10; the mod
  saves both and sets 0 / clears the bit (the window = ShGame+0x28). R3 = ShController
  +0x54 (last frame +0x94).
* Alerts: ShLevel::draw's call of vkFrameAdvance (0x157574, made every frame unless the
  game is paused) goes to LEVEL_ALERT, which draws the alert while it lasts and then goes
  on to vkFrameAdvance. It is drawn with the player HUD's message text object (ShHUD
  +0x2cc: the vtable 0xa0 call, then vk2dText::drawText, as ShHUD::drawTextMessage does),
  right-aligned at the top right (text coordinates: x 0..512, y up from the bottom).
  (Drawn from inside the HUD draw the
  text never showed: that is the wrong point of the frame.)
* Draw distance (DRAWDIST, called by FRAME after the level update): ShLevel+0x12e4c cull
  radius, vkCamera (ShCamera+0x1d0) fog range +0xad8/+0xadc (setFogRange) and near/far
  +0xab8/+0xabc/+0xac0 (setNearFar). The values found when it is switched on (or whenever
  the game changes them) are kept and put back when it is switched off.
* A second cave, ShHUD::addMenu (0x1401f8, 4500 bytes, also a dead debug-menu builder),
  holds the alerts and DRAWDIST.
* The code and its variables live in ShCamera::addMenu (0x120d70, 3080 bytes), a debug
  menu builder that nothing in the release game calls.
"""
import struct

from . import hitpoints
from .mips import Asm, hi_lo

ELF_NAME = 'SLUS_200.56'
CAVE, CAVE_SIZE = 0x120d70, 3080
DATA = 0x121880                      # 16-aligned, inside the cave, after the code
HOOK = 0x1ab048                      # 7 instructions in ShPlayLevelState::update
HOOK_ORIG = bytes.fromhex('21100202' '3c3a428c' '38004484' '3c00428c' '21200402' '09f84000' '2d280000')
VTABLE_SLOT = 0x446624               # ShSpyMotion vtable: update
SPY_UPDATE = 0x1d5b48

# freeze time: calls in the level update that go through a filter.  (address, original
# word, filter): 'ent' = only the player entity, 'dyn' = only the player's car body,
# 'skip' = not while frozen (jalr v0 sites), or a function address = not while frozen
# (jal sites: the stub jumps on to the function)
JALR_V0 = 0x0040f809
FREEZE_SITES = [
    (0x155edc, JALR_V0, 'ent'),          # entity update(dt) loop
    (0x2169e4, JALR_V0, 'dyn'),          # vkDyn::Update: each body's update
    (0x216a50, JALR_V0, 'dyn'),          # vkDyn::Update: each body's post step
    (0x1562cc, JALR_V0, 'ent'),          # ShLevel::postUpdateEntities: each entity's postUpdate
    (0x155d2c, None, 0x1dfe20),          # ShTarget::updateTarget
    (0x155d44, None, 0x1f19d0),          # ShWeapon::UpdateCraterFX
    (0x155d60, None, 0x228b60),          # vkBreakable::updateAll
    (0x156004, None, 0x154658),          # ShLevel::updateFx
]

# game functions and globals
PLAYER_UPDATE = 0x1bed20             # ShPlayer::update
PLAYER_POSTUPDATE = 0x1c0a78         # ShPlayer::postUpdate (moves the camera behind the car)
GET_MASTER_CONTROLLER = 0x130818
SET_MATRICIES = 0x11f380
MAKE_HPR = 0x2709e8                  # (matrix, h, p, r in degrees)
GET_HPR = 0x117748                   # (matrix, vec3 out)
MOTION_RESET = 0x192db0              # (motion, pos, hpr)
MOTION_SET_SPEED = 0x192cd8          # (motion, speed)
GAME_PTR = 0x356258
FRAME_ADVANCE = 0x280208             # vkFrameAdvance
FRAME_ADVANCE_CALL = 0x157574        # its call in ShLevel::draw
MAKE_XYZ = 0x271260                  # vkMatrix::makeXYZ(matrix, x, y, z)
SKY_XYZ_CALL = 0x156f9c              # ShLevel::draw: the sky dome's matrix (at the camera)
TEXT_SET_COLOR = 0x2bbb90            # vk2dText::setColor(r, g, b, a), 0..1
TEXT_DRAW = 0x2baf98                 # vk2dText::drawText(text, x, y)
VK_GET_TIME = 0x27ed18               # seconds
GET_ELAPSED = 0x12f7d0               # ShGame::getElapsedTime (the mission clock)
GET_ELAPSED_ORIG = bytes.fromhex('f0ffbd27' '0000bfff')   # its first two instructions
TIMER_SECONDS = 0x28f390             # vkTimer::getSeconds
ELAPSED_RAW_CALLS = (0x12f474, 0x12f488)                  # run loop: frame time
ELAPSED_RESET_CALL = 0x12f844                             # ShGame::resetTimer
LEVEL_PTR = 0x35625c
FRAME_DT = 0x39355c                  # seconds this frame

# variables (offsets from DATA)
FT, FC, NC, CAM, CAMSET = 0x00, 0x04, 0x08, 0x0c, 0x10
LASTLVL, UNCAP, SAVED_MS, SAVED_FLAGS = 0x14, 0x18, 0x1c, 0x5c
CPOS, CHPR = 0x20, 0x30
IN_LX, IN_LY, IN_RX, IN_RY, IN_UP, IN_DOWN, IN_FAST = 0x40, 0x44, 0x48, 0x4c, 0x50, 0x54, 0x58
TPOS, THPR, MAT = 0x60, 0x70, 0x80
NPOS, NHEAD = 0xc0, 0xcc             # no-clip: its own position and heading
ALERT_STR, ALERT_X, ALERT_END = 0xd0, 0xd4, 0xd8   # the alert shown, its x, until when
FREEZE_START, FROZEN_TOTAL = 0xe0, 0xe4             # mission clock while frozen
R3MOD = 0xe8                                       # a d-pad button was pressed while R3 was held

# alert texts: (name, flag); "<name> ON" / "<name> OFF"
ALERTS = ['FREEZE TIME', 'FREEZE CAMERA', 'NO CLIP', 'FREE CAMERA', 'UNCAPPED FPS', 'FAR VIEW']   # letters only (the font has no digits); short (left HUD)
CAVE2, CAVE2_SIZE = 0x1401f8, 4500                 # ShHUD::addMenu: alerts, draw distance
SET_FOG_RANGE, SET_NEAR_FAR = 0x2a0820, 0x2894b0   # vkCamera::setFogRange(min, max), setNearFar(n, f, x)
EXT = {}                                           # cave-2 labels, for the cave-1 code
TEST_DOCK = None                                   # tests: address of the docking check to call on Select
ALERT_OF_FLAG = {0x00: 0, 0x04: 1, 0x08: 2, 0x0c: 3}      # FT FC NC CAM
CHAR_W = 15.2                        # the HUD font's advance (ShHUD::drawTextMessage)
ALERT_RIGHT = 445                    # right edge of the alert text (text x runs 0..512): left of the speed dial
ALERT_Y = 398                        # y counts up from the bottom (the HUD's speed digits are at 383)
DATA_SIZE = 0xf0


def _frame(a, noclip_addr):
    a.label('FRAME')
    a.addiu('sp', 'sp', -0x80)
    for k, r in enumerate(('ra', 's0', 's1', 's2', 's3')):
        a.sd(r, 0x10 * k, 'sp')
    for k, f in enumerate(('f20', 'f21', 'f22')):
        a.swc1(f, 0x60 + 4 * k, 'sp')
    a.move('s0', 'a0')                                   # level
    a.li('s1', DATA)
    a.jal(GET_MASTER_CONTROLLER)
    a.nop()
    a.move('s2', 'v0')                                   # controller
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.lw('s3', 0x2304, 't0')                             # player
    # a new level: the d-pad toggles start off
    a.lw('t0', LASTLVL, 's1')
    a.beq('t0', 's0', 'samelvl')
    a.nop()
    a.sw('s0', LASTLVL, 's1')
    for f in (FT, FC, NC, CAM, CAMSET, FROZEN_TOTAL):
        a.sw('zero', f, 's1')
    a.label('samelvl')
    if TEST_DOCK:                                        # tests only: Select = a van docking
        a.lw('t0', 0x18, 's2')
        a.lw('t1', 0x58, 's2')
        a.beq('t0', 'zero', 'tdskip')
        a.nop()
        a.bne('t1', 'zero', 'tdskip')
        a.nop()
        a.addiu('sp', 'sp', -0x10)
        a.sd('s4', 0, 'sp')
        a.move('s4', 's3')
        a.jal(TEST_DOCK)
        a.nop()
        a.ld('s4', 0, 'sp')
        a.addiu('sp', 'sp', 0x10)
        a.label('tdskip')
    # R3: uncapped framerate on / off (the window's frame limiter and vsync wait), when
    # R3 is let go - unless it was used as the modifier for R3 + d-pad meanwhile
    a.lw('t0', 0x54, 's2')
    a.lw('t1', 0x94, 's2')
    a.beq('t0', 'zero', 'r3notpress')
    a.nop()
    a.bne('t1', 'zero', 'r3notpress')
    a.nop()
    a.sw('zero', R3MOD, 's1')                            # a new press: not a modifier yet
    a.label('r3notpress')
    a.bne('t0', 'zero', 'skipr3')                        # still held
    a.nop()
    a.beq('t1', 'zero', 'skipr3')                        # was not held
    a.nop()
    a.lw('t2', R3MOD, 's1')
    a.bne('t2', 'zero', 'skipr3')                        # it was a modifier: no toggle
    a.nop()
    a.lui('t3', hi_lo(GAME_PTR)[0])
    a.lw('t3', hi_lo(GAME_PTR)[1], 't3')
    a.lw('t3', 0x28, 't3')                               # vkWindow
    a.beq('t3', 'zero', 'skipr3')
    a.nop()
    a.lw('t2', UNCAP, 's1')
    a.xori('t2', 't2', 1)
    a.sw('t2', UNCAP, 's1')
    a.sw('t3', TPOS, 's1')                               # (keep the window over the call)
    a.addiu('a0', 'zero', 2 * 4)
    a.jal(EXT['SET_ALERT'])
    a.addu('a0', 'a0', 't2')
    a.lw('t3', TPOS, 's1')
    a.lw('t2', UNCAP, 's1')
    a.beq('t2', 'zero', 'recap')
    a.nop()
    a.lw('t0', 0xc, 't3')                                # save, then no limit
    a.sw('t0', SAVED_MS, 's1')
    a.lw('t0', 8, 't3')
    a.sw('t0', SAVED_FLAGS, 's1')
    a.sw('zero', 0xc, 't3')
    a.addiu('t1', 'zero', -0x11)                         # ~0x10
    a.and_('t0', 't0', 't1')
    a.b('skipr3')
    a.sw('t0', 8, 't3')
    a.label('recap')
    a.lw('t0', SAVED_MS, 's1')
    a.sw('t0', 0xc, 't3')
    a.lw('t0', SAVED_FLAGS, 's1')
    a.andi('t0', 't0', 0x10)
    a.lw('t1', 8, 't3')
    a.or_('t1', 't1', 't0')
    a.sw('t1', 8, 't3')
    a.label('skipr3')
    # while R3 is held the d-pad is the second layer (DRAWDIST reads R3 + Up): a press
    # marks R3 as a modifier and the d-pad's own toggles are skipped
    a.lw('t0', 0x54, 's2')
    a.beq('t0', 'zero', 'layer1')
    a.nop()
    for cur in (0x40, 0x44, 0x48, 0x4c):
        a.lw('t0', cur, 's2')
        a.lw('t1', cur + 0x40, 's2')
        a.beq('t0', 'zero', f'l2n{cur:x}')
        a.nop()
        a.bne('t1', 'zero', f'l2n{cur:x}')
        a.nop()
        a.addiu('t2', 'zero', 1)
        a.sw('t2', R3MOD, 's1')
        a.label(f'l2n{cur:x}')
    a.b('dpaddone')
    a.nop()
    a.label('layer1')
    # d-pad: a press (down now, up last frame) toggles
    for cur, flag in ((0x40, FT), (0x44, FC), (0x48, NC), (0x4c, CAM)):
        skip = f'skip{cur:x}'
        a.lw('t0', cur, 's2')
        a.lw('t1', cur + 0x40, 's2')
        a.beq('t0', 'zero', skip)
        a.nop()
        a.bne('t1', 'zero', skip)
        a.nop()
        a.lw('t2', flag, 's1')
        a.xori('t2', 't2', 1)
        a.sw('t2', flag, 's1')
        a.addiu('a0', 'zero', 2 * ALERT_OF_FLAG[flag])
        a.jal(EXT['SET_ALERT'])
        a.addu('a0', 'a0', 't2')                         # + 1 = ON
        a.lw('t2', flag, 's1')
        if flag == FT:                                   # the mission clock stops / goes on
            a.lui('a0', hi_lo(GAME_PTR)[0])
            a.lw('a0', hi_lo(GAME_PTR)[1], 'a0')
            a.jal('GE_RAW')
            a.nop()
            a.lw('t2', FT, 's1')
            a.beq('t2', 'zero', 'ftoff')
            a.nop()
            a.b(skip)
            a.swc1('f0', FREEZE_START, 's1')             # frozen from now
            a.label('ftoff')
            a.lwc1('f1', FREEZE_START, 's1')             # total += now - start
            a.sub_s('f0', 'f0', 'f1')
            a.lwc1('f1', FROZEN_TOTAL, 's1')
            a.add_s('f1', 'f1', 'f0')
            a.swc1('f1', FROZEN_TOTAL, 's1')
        if flag == NC:                                   # no-clip on: from where the car is
            a.beq('t2', 'zero', skip)
            a.nop()
            a.beq('s3', 'zero', skip)
            a.nop()
            a.lw('a0', 0x30, 's3')
            for i in range(3):
                a.lw('t0', 0x170 + 4 * i, 'a0')
                a.sw('t0', NPOS + 4 * i, 's1')
            a.addiu('a0', 'a0', 0x140)
            a.jal(GET_HPR)
            a.addiu('a1', 's1', THPR)
            a.lw('t0', THPR, 's1')
            a.sw('t0', NHEAD, 's1')
        if flag == CAM:                                  # starting the free camera: where the camera is now
            a.beq('t2', 'zero', skip)
            a.nop()
            a.beq('s3', 'zero', skip)
            a.nop()
            a.lw('a0', 0xc48, 's3')
            a.beq('a0', 'zero', skip)
            a.nop()
            for i in range(3):
                a.lw('t0', 0x160 + 4 * i, 'a0')
                a.sw('t0', CPOS + 4 * i, 's1')
            a.addiu('a0', 'a0', 0x130)
            a.jal(GET_HPR)
            a.addiu('a1', 's1', CHPR)
        a.label(skip)
    a.label('dpaddone')
    # the camera stops following the car while frozen or free (ShGame+0x38)
    a.lw('t0', FC, 's1')
    a.lw('t1', CAM, 's1')
    a.or_('t0', 't0', 't1')
    a.lui('t2', hi_lo(GAME_PTR)[0])
    a.lw('t2', hi_lo(GAME_PTR)[1], 't2')
    a.beq('t0', 'zero', 'camoff')
    a.nop()
    a.addiu('t3', 'zero', 1)
    a.sw('t3', 0x38, 't2')
    a.b('camdone')
    a.sw('t3', CAMSET, 's1')
    a.label('camoff')
    a.lw('t3', CAMSET, 's1')
    a.beq('t3', 'zero', 'camdone')
    a.nop()
    a.sw('zero', 0x38, 't2')
    a.sw('zero', CAMSET, 's1')
    a.label('camdone')
    # free camera: take the stick input for the camera; the game gets none (the d-pad
    # flags stay, or a held button would toggle again next frame)
    a.lw('t0', CAM, 's1')
    a.beq('t0', 'zero', 'noinput')
    a.nop()
    for src, dst in ((0x08, IN_LX), (0x10, IN_LY), (0x0c, IN_RX), (0x14, IN_RY),
                     (0x38, IN_UP), (0x30, IN_DOWN), (0x24, IN_FAST)):
        a.lw('t0', src, 's2')
        a.sw('t0', dst, 's1')
    for off in range(0x08, 0x40, 4):                    # not the d-pad, L3 or R3 (toggles)
        a.sw('zero', off, 's2')
    a.label('noinput')
    # no-clip: move (unless the free camera has the stick) and put the car there
    a.jal('NC_STEP')
    a.addiu('a0', 'zero', 1)
    # the level update (as the game did it); freeze time filters calls inside it
    a.lui('v0', 1)
    a.addu('v0', 's0', 'v0')
    a.lw('v0', 0x3a3c, 'v0')
    a.lh('a0', 0x38, 'v0')
    a.lw('v0', 0x3c, 'v0')
    a.addu('a0', 's0', 'a0')
    a.jalr('v0')
    a.move('a1', 'zero')
    a.jal('NC_STEP')                                     # no-clip: the car back where it belongs
    a.move('a0', 'zero')
    a.jal(EXT['DRAWDIST'])                               # R3 + Up: draw distance x2
    a.nop()
    # free camera: move, then place the camera
    a.lw('t0', CAM, 's1')
    a.beq('t0', 'zero', 'done')
    a.nop()
    a.beq('s3', 'zero', 'done')
    a.nop()
    a.lui('t0', hi_lo(FRAME_DT)[0])
    a.lwc1('f20', hi_lo(FRAME_DT)[1], 't0')             # dt
    a.lif('f21', 30.0)                                   # units per second
    a.lw('t0', IN_FAST, 's1')
    a.beq('t0', 'zero', 'cslow')
    a.nop()
    a.lif('f21', 150.0)
    a.label('cslow')
    a.mul_s('f21', 'f21', 'f20')                         # step this frame
    a.lif('f22', 100.0)                                  # degrees per second
    a.mul_s('f22', 'f22', 'f20')
    a.lwc1('f0', IN_RX, 's1')
    a.mul_s('f0', 'f0', 'f22')
    a.lwc1('f1', CHPR, 's1')
    a.sub_s('f1', 'f1', 'f0')
    a.swc1('f1', CHPR, 's1')
    a.lwc1('f0', IN_RY, 's1')
    a.mul_s('f0', 'f0', 'f22')
    a.lwc1('f1', CHPR + 4, 's1')
    a.sub_s('f1', 'f1', 'f0')
    a.swc1('f1', CHPR + 4, 's1')
    a.addiu('a0', 's1', MAT)
    a.lwc1('f12', CHPR, 's1')
    a.lwc1('f13', CHPR + 4, 's1')
    a.jal(MAKE_HPR)
    a.mtc1('zero', 'f14')
    a.lwc1('f0', IN_LY, 's1')                           # stick up = +
    a.mul_s('f0', 'f0', 'f21')                           # forward
    a.lwc1('f1', IN_LX, 's1')
    a.mul_s('f1', 'f1', 'f21')                           # right
    for i in range(3):
        a.lwc1('f2', MAT + 0x10 + 4 * i, 's1')
        a.mul_s('f2', 'f2', 'f0')
        a.lwc1('f3', MAT + 4 * i, 's1')
        a.mul_s('f3', 'f3', 'f1')
        a.add_s('f2', 'f2', 'f3')
        a.lwc1('f4', CPOS + 4 * i, 's1')
        a.add_s('f4', 'f4', 'f2')
        a.swc1('f4', CPOS + 4 * i, 's1')
    a.lw('t0', IN_UP, 's1')
    a.lw('t1', IN_DOWN, 's1')
    a.subu('t0', 't0', 't1')
    a.mtc1('t0', 'f5')
    a.cvt_s_w('f5', 'f5')
    a.mul_s('f5', 'f5', 'f21')
    a.lwc1('f4', CPOS + 8, 's1')
    a.add_s('f4', 'f4', 'f5')
    a.swc1('f4', CPOS + 8, 's1')
    for i in range(3):
        a.lw('t0', CPOS + 4 * i, 's1')
        a.sw('t0', MAT + 0x30 + 4 * i, 's1')
    a.lw('a0', 0xc48, 's3')
    a.beq('a0', 'zero', 'done')
    a.nop()
    for k in range(16):
        a.lw('t0', MAT + 4 * k, 's1')
        a.sw('t0', 0x130 + 4 * k, 'a0')
    a.jal(SET_MATRICIES)
    a.nop()
    a.label('done')
    for k, r in enumerate(('ra', 's0', 's1', 's2', 's3')):
        a.ld(r, 0x10 * k, 'sp')
    for k, f in enumerate(('f20', 'f21', 'f22')):
        a.lwc1(f, 0x60 + 4 * k, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x80)


def _noclip(a):
    a.label('NOCLIP')
    a.li('t0', DATA)
    a.lw('t1', NC, 't0')
    a.beq('t1', 'zero', 'orig')
    a.nop()
    a.lui('t1', hi_lo(LEVEL_PTR)[0])
    a.lw('t1', hi_lo(LEVEL_PTR)[1], 't1')
    a.beq('t1', 'zero', 'orig')
    a.nop()
    a.lui('t2', 1)
    a.addu('t1', 't1', 't2')
    a.lw('t1', 0x2304, 't1')                             # player
    a.beq('t1', 'zero', 'orig')
    a.nop()
    a.lw('t1', 0x30, 't1')                               # its motion
    a.beq('t1', 'a0', 'step')
    a.nop()
    a.label('orig')
    a.j(SPY_UPDATE)
    a.nop()
    a.label('step')
    a.jr('ra')                                           # no physics for the car in no-clip
    a.nop()


def _nc_step(a):
    """NC_STEP(a0 = 1: move by the stick first): the car to the no-clip position, level,
    at rest. Called from FRAME (s1 = DATA, s2 = controller, s3 = player)."""
    a.label('NC_STEP')
    a.lw('t0', NC, 's1')
    a.beq('t0', 'zero', 'ncret')
    a.nop()
    a.beq('s3', 'zero', 'ncret')
    a.nop()
    a.addiu('sp', 'sp', -0x40)
    a.sd('ra', 0, 'sp')
    a.sd('s4', 0x10, 'sp')
    a.swc1('f20', 0x20, 'sp')
    a.swc1('f21', 0x24, 'sp')
    a.move('s4', 'a0')
    a.beq('s4', 'zero', 'ncplace')
    a.nop()
    a.lw('t0', CAM, 's1')                                # the free camera has the stick
    a.bne('t0', 'zero', 'ncplace')
    a.nop()
    a.lui('t0', hi_lo(FRAME_DT)[0])
    a.lwc1('f20', hi_lo(FRAME_DT)[1], 't0')
    a.lif('f21', 40.0)
    a.lw('t0', 0x24, 's2')                               # Square = fast
    a.beq('t0', 'zero', 'ncslow')
    a.nop()
    a.lif('f21', 160.0)
    a.label('ncslow')
    a.mul_s('f21', 'f21', 'f20')                         # step this frame
    a.lif('f1', 120.0)                                   # turn: degrees per second
    a.mul_s('f1', 'f1', 'f20')
    a.lwc1('f0', 0x08, 's2')                             # left stick x turns
    a.mul_s('f0', 'f0', 'f1')
    a.lwc1('f2', NHEAD, 's1')
    a.sub_s('f2', 'f2', 'f0')
    a.swc1('f2', NHEAD, 's1')
    a.addiu('a0', 's1', MAT)                             # forward of the heading
    a.mov_s('f12', 'f2')
    a.mtc1('zero', 'f13')
    a.jal(MAKE_HPR)
    a.mtc1('zero', 'f14')
    a.lwc1('f0', 0x10, 's2')                             # left stick y moves (up = +)
    a.mul_s('f0', 'f0', 'f21')
    for i in range(3):
        a.lwc1('f2', MAT + 0x10 + 4 * i, 's1')
        a.mul_s('f2', 'f2', 'f0')
        a.lwc1('f4', NPOS + 4 * i, 's1')
        a.add_s('f4', 'f4', 'f2')
        a.swc1('f4', NPOS + 4 * i, 's1')
    a.lw('t0', 0x38, 's2')                               # R1 up, L1 down
    a.lw('t1', 0x30, 's2')
    a.subu('t0', 't0', 't1')
    a.mtc1('t0', 'f5')
    a.cvt_s_w('f5', 'f5')
    a.mul_s('f5', 'f5', 'f21')
    a.lwc1('f4', NPOS + 8, 's1')
    a.add_s('f4', 'f4', 'f5')
    a.swc1('f4', NPOS + 8, 's1')
    a.label('ncplace')
    a.lw('t0', NHEAD, 's1')
    a.sw('t0', THPR, 's1')
    a.sw('zero', THPR + 4, 's1')
    a.sw('zero', THPR + 8, 's1')
    a.lw('a0', 0x30, 's3')                               # the car's motion
    a.beq('a0', 'zero', 'ncdone')
    a.addiu('a1', 's1', NPOS)
    a.jal(MOTION_RESET)
    a.addiu('a2', 's1', THPR)
    a.lw('a0', 0x30, 's3')
    a.jal(MOTION_SET_SPEED)
    a.mtc1('zero', 'f12')
    a.label('ncdone')
    a.ld('ra', 0, 'sp')
    a.ld('s4', 0x10, 'sp')
    a.lwc1('f20', 0x20, 'sp')
    a.lwc1('f21', 0x24, 'sp')
    a.addiu('sp', 'sp', 0x40)
    a.label('ncret')
    a.jr('ra')
    a.nop()


def _filters(a):
    """Freeze-time filters, entered by jal from the sites (a0 = the object, v0 = the
    function for jalr sites). They return at once while time is frozen, otherwise go on
    to the function with ra untouched (so it returns straight to the game)."""
    def frozen(skip_label):
        a.li('t8', DATA)
        a.lw('t8', FT, 't8')
        a.beq('t8', 'zero', skip_label)
        a.nop()

    def player_into(reg, done):
        a.lui(reg, hi_lo(LEVEL_PTR)[0])
        a.lw(reg, hi_lo(LEVEL_PTR)[1], reg)
        a.beq(reg, 'zero', done)
        a.lui('t9', 1)
        a.addu(reg, reg, 't9')
        a.lw(reg, 0x2304, reg)

    a.label('F_ENT')                     # only the player's entity updates
    frozen('F_GO')
    for fn in (PLAYER_UPDATE, PLAYER_POSTUPDATE):     # the player's own update / camera follow
        a.li('t8', fn)
        a.beq('t8', 'v0', 'F_GO')
        a.nop()
    player_into('t8', 'F_RET')
    a.beq('t8', 'a0', 'F_GO')
    a.nop()
    a.label('F_RET')
    a.jr('ra')
    a.nop()
    a.label('F_GO')
    a.jr('v0')
    a.nop()
    a.label('F_DYN')                     # only the player's car body
    frozen('F_GO')
    player_into('t8', 'F_RET')
    a.beq('t8', 'zero', 'F_RET')
    a.nop()
    a.lw('t8', 0x30, 't8')
    a.beq('t8', 'a0', 'F_GO')
    a.nop()
    a.jr('ra')
    a.nop()
    a.label('F_SKIP')                    # jalr site: not while frozen
    frozen('F_GO')
    a.jr('ra')
    a.nop()
    for addr, _w, kind in FREEZE_SITES:  # jal sites: not while frozen, else the function
        if isinstance(kind, int):
            a.label(f'F_{kind:x}')
            go = f'F_GO_{kind:x}'
            frozen(go)
            a.jr('ra')
            a.nop()
            a.label(go)
            a.j(kind)
            a.nop()


def _alerts(a):
    """SET_ALERT(a0 = 2 * alert + on): show it for 2 s.  LEVEL_ALERT: the alert while it
    lasts, then vkFrameAdvance."""
    a.label('SET_ALERT')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0, 'sp')
    a.sd('s0', 0x10, 'sp')
    a.sll('s0', 'a0', 3)                                 # table entry: 8 bytes
    a.li('t0', 'ALERT_TABLE')
    a.addu('s0', 's0', 't0')
    a.jal(VK_GET_TIME)
    a.nop()
    a.lif('f1', 2.0)
    a.add_s('f0', 'f0', 'f1')
    a.li('t0', DATA)
    a.swc1('f0', ALERT_END, 't0')
    a.lw('t1', 0, 's0')
    a.sw('t1', ALERT_STR, 't0')
    a.lw('t1', 4, 's0')
    a.sw('t1', ALERT_X, 't0')
    a.ld('ra', 0, 'sp')
    a.ld('s0', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)

    a.label('LEVEL_ALERT')
    a.addiu('sp', 'sp', -0x30)
    a.sd('ra', 0, 'sp')
    a.sd('s0', 0x10, 'sp')
    a.sd('s1', 0x20, 'sp')
    a.li('s1', DATA)
    a.lw('t0', ALERT_STR, 's1')
    a.beq('t0', 'zero', 'haldone')
    a.nop()
    a.lui('s0', hi_lo(LEVEL_PTR)[0])                     # the player's HUD
    a.lw('s0', hi_lo(LEVEL_PTR)[1], 's0')
    a.beq('s0', 'zero', 'haldone')
    a.lui('t0', 1)
    a.addu('s0', 's0', 't0')
    a.lw('s0', 0x2304, 's0')
    a.beq('s0', 'zero', 'haldone')
    a.nop()
    a.lw('s0', 0xdf0, 's0')
    a.beq('s0', 'zero', 'haldone')
    a.nop()
    a.jal(VK_GET_TIME)
    a.nop()
    a.lwc1('f1', ALERT_END, 's1')
    a.c_lt_s('f1', 'f0')                                 # over?
    a.bc1t('halclear')
    a.nop()
    a.lw('a0', 0x2cc, 's0')                              # the HUD's message text
    a.beq('a0', 'zero', 'haldone')
    a.nop()
    a.lif('f12', 1.0)
    a.mov_s('f13', 'f12')
    a.mov_s('f14', 'f12')
    a.jal(TEXT_SET_COLOR)
    a.mov_s('f15', 'f12')
    a.lw('v1', 0x2cc, 's0')
    a.lw('v0', 4, 'v1')
    a.lh('a0', 0xa0, 'v0')
    a.lw('v0', 0xa4, 'v0')
    a.jalr('v0')
    a.addu('a0', 'a0', 'v1')
    a.lw('a0', 0x2cc, 's0')
    a.lw('a1', ALERT_STR, 's1')
    a.lw('a2', ALERT_X, 's1')
    a.jal(TEXT_DRAW)
    a.addiu('a3', 'zero', ALERT_Y)
    a.b('haldone')
    a.nop()
    a.label('halclear')
    a.sw('zero', ALERT_STR, 's1')
    a.label('haldone')
    a.ld('ra', 0, 'sp')
    a.ld('s0', 0x10, 'sp')
    a.ld('s1', 0x20, 'sp')
    a.j(FRAME_ADVANCE)                                   # on to what the game called
    a.addiu('sp', 'sp', 0x30)

    texts = [f'{n} {st}' for n in ALERTS for st in ('OFF', 'ON')]
    a.label('ALERT_TABLE')
    for k, t in enumerate(texts):
        a.addr_word(f'ALERT_S{k}')
        a.word(max(8, int(ALERT_RIGHT - len(t) * CHAR_W)))
    for k, t in enumerate(texts):
        a.label(f'ALERT_S{k}')
        a.raw(t.encode('ascii') + b'\0')


def _elapsed(a):
    """GE_RAW = the original ShGame::getElapsedTime; GE_WRAP = it minus the time frozen;
    GE_RESET = frozen total 0 (the timer is being reset), then GE_RAW."""
    a.label('GE_RAW')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.jal(TIMER_SECONDS)
    a.lw('a0', 0x24, 'a0')
    a.ld('ra', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x10)
    a.label('GE_WRAP')
    a.addiu('sp', 'sp', -0x10)
    a.sd('ra', 0, 'sp')
    a.jal('GE_RAW')
    a.nop()
    a.li('t0', DATA)
    a.lw('t1', FT, 't0')
    a.beq('t1', 'zero', 'genotfrozen')
    a.nop()
    a.lwc1('f0', FREEZE_START, 't0')                     # held still while frozen
    a.label('genotfrozen')
    a.lwc1('f1', FROZEN_TOTAL, 't0')
    a.sub_s('f0', 'f0', 'f1')
    a.ld('ra', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x10)
    a.label('GE_RESET')
    a.li('t0', DATA)
    a.sw('zero', FROZEN_TOTAL, 't0')
    a.j('GE_RAW')
    a.sw('zero', FT, 't0')


DD_ON, DD_APPLIED, DD_BASE_CULL, DD_APP_CULL = 0x00, 0x04, 0x08, 0x0c
DD_BASE_FMIN, DD_BASE_FMAX, DD_APP_FMIN, DD_APP_FMAX, DD_BASE_FAR, DD_APP_FAR = 0x10, 0x14, 0x18, 0x1c, 0x20, 0x24


def _drawdist(a, toggle_only=False):
    """DRAWDIST (from FRAME: s0 = the level, s2 = the controller, s3 = the player)."""
    a.label('DRAWDIST')
    a.addiu('sp', 'sp', -0x40)
    a.sd('ra', 0, 'sp')
    a.sd('s4', 0x10, 'sp')
    a.sd('s5', 0x20, 'sp')
    a.li('s4', 'DD_DATA')
    a.lw('t0', 0x54, 's2')                               # R3 held ...
    a.beq('t0', 'zero', 'ddnot')
    a.nop()
    a.lw('t0', 0x48, 's2')                               # ... and Up pressed (down now, up last frame)
    a.lw('t1', 0x88, 's2')
    a.beq('t0', 'zero', 'ddnot')
    a.nop()
    a.bne('t1', 'zero', 'ddnot')
    a.nop()
    a.lw('t2', DD_ON, 's4')
    a.xori('t2', 't2', 1)
    a.sw('t2', DD_ON, 's4')
    a.addiu('a0', 'zero', 2 * ALERTS.index('FAR VIEW'))
    a.jal('SET_ALERT')
    a.addu('a0', 'a0', 't2')
    a.label('ddnot')
    if toggle_only:                                      # leveldraw.py does the work (with its per-level factor)
        a.b('ddret')
        a.nop()
    a.beq('s3', 'zero', 'ddret')
    a.nop()
    a.lw('s5', 0xc48, 's3')                              # ShCamera
    a.beq('s5', 'zero', 'ddret')
    a.nop()
    a.lw('s5', 0x1d0, 's5')                              # its vkCamera
    a.beq('s5', 'zero', 'ddret')
    a.nop()
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')                             # level + 0x10000
    a.lw('t2', DD_ON, 's4')
    a.bne('t2', 'zero', 'ddon')
    a.nop()
    # off: put back what it changed
    a.lw('t3', DD_APPLIED, 's4')
    a.beq('t3', 'zero', 'ddret')
    a.nop()
    a.sw('zero', DD_APPLIED, 's4')
    a.lwc1('f0', DD_BASE_CULL, 's4')
    a.swc1('f0', 0x2e4c, 't0')
    a.move('a0', 's5')
    a.lwc1('f12', DD_BASE_FMIN, 's4')
    a.jal(SET_FOG_RANGE)
    a.lwc1('f13', DD_BASE_FMAX, 's4')
    a.move('a0', 's5')
    a.lwc1('f12', 0xab8, 's5')
    a.lwc1('f13', DD_BASE_FAR, 's4')
    a.jal(SET_NEAR_FAR)
    a.lwc1('f14', 0xac0, 's5')
    a.b('ddret')
    a.nop()
    a.label('ddon')
    a.lw('t3', DD_APPLIED, 's4')
    a.lwc1('f0', 0x2e4c, 't0')                           # cull radius
    a.lwc1('f1', DD_APP_CULL, 's4')
    a.beq('t3', 'zero', 'cullnew')
    a.nop()
    a.c_eq_s('f0', 'f1')
    a.bc1t('cullok')
    a.nop()
    a.label('cullnew')
    a.swc1('f0', DD_BASE_CULL, 's4')
    a.add_s('f0', 'f0', 'f0')
    a.swc1('f0', DD_APP_CULL, 's4')
    a.swc1('f0', 0x2e4c, 't0')
    a.label('cullok')
    a.lwc1('f0', 0xad8, 's5')                            # fog range
    a.lwc1('f2', 0xadc, 's5')
    a.lwc1('f1', DD_APP_FMIN, 's4')
    a.lwc1('f3', DD_APP_FMAX, 's4')
    a.beq('t3', 'zero', 'fognew')
    a.nop()
    a.c_eq_s('f0', 'f1')
    a.bc1f('fognew')
    a.nop()
    a.c_eq_s('f2', 'f3')
    a.bc1t('fogok')
    a.nop()
    a.label('fognew')
    a.swc1('f0', DD_BASE_FMIN, 's4')
    a.swc1('f2', DD_BASE_FMAX, 's4')
    a.add_s('f12', 'f0', 'f0')
    a.add_s('f13', 'f2', 'f2')
    a.swc1('f12', DD_APP_FMIN, 's4')
    a.swc1('f13', DD_APP_FMAX, 's4')
    a.jal(SET_FOG_RANGE)
    a.move('a0', 's5')
    a.label('fogok')
    a.lw('t3', DD_APPLIED, 's4')
    a.lwc1('f0', 0xabc, 's5')                            # far clip
    a.lwc1('f1', DD_APP_FAR, 's4')
    a.beq('t3', 'zero', 'farnew')
    a.nop()
    a.c_eq_s('f0', 'f1')
    a.bc1t('farok')
    a.nop()
    a.label('farnew')
    a.swc1('f0', DD_BASE_FAR, 's4')
    a.add_s('f13', 'f0', 'f0')
    a.swc1('f13', DD_APP_FAR, 's4')
    a.move('a0', 's5')
    a.lwc1('f12', 0xab8, 's5')
    a.jal(SET_NEAR_FAR)
    a.lwc1('f14', 0xac0, 's5')
    a.label('farok')
    a.addiu('t3', 'zero', 1)
    a.sw('t3', DD_APPLIED, 's4')
    a.label('ddret')
    a.ld('ra', 0, 'sp')
    a.ld('s4', 0x10, 'sp')
    a.ld('s5', 0x20, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x40)


def _skyxyz(a):
    """SKYXYZ (in place of ShLevel::draw's makeXYZ for the sky dome): the dome's matrix,
    scaled x2 while the draw distance is doubled, so the far scenery stays inside it."""
    a.label('SKYXYZ')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0, 'sp')
    a.sd('s0', 0x10, 'sp')
    a.jal(MAKE_XYZ)
    a.move('s0', 'a0')
    a.li('t0', 'DD_DATA')
    a.lw('t1', DD_ON, 't0')
    a.beq('t1', 'zero', 'skyret')
    a.nop()
    a.lif('f1', 2.0)
    for off in (0x00, 0x14, 0x28):
        a.lwc1('f0', off, 's0')
        a.mul_s('f0', 'f0', 'f1')
        a.swc1('f0', off, 's0')
    a.label('skyret')
    a.ld('ra', 0, 'sp')
    a.ld('s0', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)


def build_cave2(toggle_only=False):
    """-> (cave 2 bytes, labels): the alerts and DRAWDIST, with their data."""
    a = Asm(CAVE2)
    _alerts(a)
    _drawdist(a, toggle_only)
    _skyxyz(a)
    while a.pc % 16:
        a.nop()
    a.label('DD_DATA')
    a.raw(bytes(0x30))
    code = a.assemble()
    assert len(code) <= CAVE2_SIZE, len(code)
    return code + bytes(CAVE2_SIZE - len(code)), dict(a.labels)


def dd_on_address(external=True):
    """Where the FAR VIEW toggle flag is (for leveldraw.py)."""
    return build_cave2(external)[1]['DD_DATA'] + DD_ON


def build_code(toggle_only=False):
    """-> (cave bytes, FRAME address, NOCLIP address); cave 2 in build_code.cave2"""
    blob2, labels2 = build_cave2(toggle_only)
    EXT.clear()
    EXT.update(labels2)
    a = Asm(CAVE)
    _frame(a, None)
    _noclip(a)
    _nc_step(a)
    _filters(a)
    _elapsed(a)
    code = a.assemble()
    build_code.labels = dict(a.labels)
    build_code.labels.update(labels2)
    build_code.cave2 = blob2
    assert CAVE + len(code) <= DATA, f'code too big: {len(code)} bytes'
    blob = code + bytes(DATA - CAVE - len(code)) + bytes(DATA_SIZE)
    blob += bytes(CAVE_SIZE - len(blob))
    return blob, a.labels['FRAME'], a.labels['NOCLIP']


def _hook_bytes(frame):
    a = Asm(HOOK)
    a.move('a0', 's0')
    a.jal(frame)
    for _ in range(5):
        a.nop()
    return a.assemble()


def is_patched(elf):
    o = hitpoints.v2o(elf, VTABLE_SLOT)
    return struct.unpack_from('<I', elf, o)[0] != SPY_UPDATE


def patch(elf, external_dd=False):
    """The game program with the debug mod in. Raises if the program is not the one the
    mod was made for. external_dd: leveldraw.py is in and does the draw distance and the
    sky dome (the debug mod only toggles FAR VIEW)."""
    if is_patched(elf):
        return elf
    b = bytearray(elf)
    oh = hitpoints.v2o(elf, HOOK)
    if bytes(b[oh:oh + len(HOOK_ORIG)]) != HOOK_ORIG:
        raise ValueError('The game program is not the expected version (the level update hook differs)')
    blob, frame, noclip = build_code(external_dd)
    labels = build_code.labels
    sites = []
    for addr, word, kind in FREEZE_SITES:
        o = hitpoints.v2o(elf, addr)
        cur = struct.unpack_from('<I', b, o)[0]
        if isinstance(kind, int):
            word = (3 << 26) | ((kind >> 2) & 0x3ffffff)       # jal kind
            target = labels[f'F_{kind:x}']
        else:
            target = labels[{'ent': 'F_ENT', 'dyn': 'F_DYN', 'skip': 'F_SKIP'}[kind]]
        if cur != word:
            raise ValueError(f'The game program is not the expected version (call at {addr:#x} differs)')
        sites.append((o, (3 << 26) | ((target >> 2) & 0x3ffffff)))
    oa = hitpoints.v2o(elf, FRAME_ADVANCE_CALL)
    if struct.unpack_from('<I', b, oa)[0] != (3 << 26) | (FRAME_ADVANCE >> 2):
        raise ValueError('The game program is not the expected version (frame advance call differs)')
    sites.append((oa, (3 << 26) | ((labels['LEVEL_ALERT'] >> 2) & 0x3ffffff)))
    osk = hitpoints.v2o(elf, SKY_XYZ_CALL)
    if not external_dd:                                  # (with leveldraw.py in, the call is its own)
        if struct.unpack_from('<I', b, osk)[0] != (3 << 26) | (MAKE_XYZ >> 2):
            raise ValueError('The game program is not the expected version (sky dome call differs)')
        sites.append((osk, (3 << 26) | ((labels['SKYXYZ'] >> 2) & 0x3ffffff)))
    og = hitpoints.v2o(elf, GET_ELAPSED)
    if bytes(b[og:og + 8]) != GET_ELAPSED_ORIG:
        raise ValueError('The game program is not the expected version (getElapsedTime differs)')
    jal_ge = (3 << 26) | (GET_ELAPSED >> 2)
    for addr, target in [(x, 'GE_RAW') for x in ELAPSED_RAW_CALLS] + [(ELAPSED_RESET_CALL, 'GE_RESET')]:
        o = hitpoints.v2o(elf, addr)
        if struct.unpack_from('<I', b, o)[0] != jal_ge:
            raise ValueError(f'The game program is not the expected version (call at {addr:#x} differs)')
        sites.append((o, (3 << 26) | ((labels[target] >> 2) & 0x3ffffff)))
    sites.append((og, (2 << 26) | ((labels['GE_WRAP'] >> 2) & 0x3ffffff)))     # j GE_WRAP
    sites.append((og + 4, 0))                                                   # nop
    oc = hitpoints.v2o(elf, CAVE)
    b[oc:oc + CAVE_SIZE] = blob
    oc2 = hitpoints.v2o(elf, CAVE2)
    b[oc2:oc2 + CAVE2_SIZE] = build_code.cave2
    b[oh:oh + len(HOOK_ORIG)] = _hook_bytes(frame)
    struct.pack_into('<I', b, hitpoints.v2o(elf, VTABLE_SLOT), noclip)
    for o, w in sites:
        struct.pack_into('<I', b, o, w)
    return bytes(b)


def restore(elf, orig):
    """The debug mod taken out again (bytes back from the original program)."""
    if not is_patched(elf):
        return elf
    b = bytearray(elf)
    for va, n in [(CAVE, CAVE_SIZE), (CAVE2, CAVE2_SIZE), (HOOK, len(HOOK_ORIG)), (VTABLE_SLOT, 4), (FRAME_ADVANCE_CALL, 4), (SKY_XYZ_CALL, 4),
                  (GET_ELAPSED, 8), (ELAPSED_RESET_CALL, 4)] + [(x, 4) for x in ELAPSED_RAW_CALLS] + \
            [(a, 4) for a, _w, _k in FREEZE_SITES]:
        o = hitpoints.v2o(elf, va)
        b[o:o + n] = orig[o:o + n]
    return bytes(b)
