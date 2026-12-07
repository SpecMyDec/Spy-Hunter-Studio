"""Widescreen / ultrawide (16:9, 21:9, 32:9) for PCSX2 with the aspect ratio on Stretch.
(research/widescreen.md: static RE of SLUS_200.56.)

3D: the game's cameras are already Hor+ (vertical FOV fixed, horizontal from the aspect);
the only 4:3 lock is the 1/aspect 0.75 in vkWindow::calcPAR (lui at 0x2af828). One word
widens the projection, the frustum and the culling together.

2D: the emulator stretches the 640-wide picture, so the HUD would stretch too. A code cave
(ShArtGui::drawOverlay 0x1fdb48, dead debug code) squeezes the HUD horizontally by
s = (4/3) / aspect: a mode word G set around ShHUD::draw's calls (copy of the function) and
the objective message; hooks in vkSprite::build, vkSpriteTriFan::setRot, vk2dText::drawText
and the 12 ShDial geometry sites scale x about the screen centre (G = 1) or about each
primitive's own centre (G = 2: pippers and reticles, which sit on projected targets).
Sprites 640+ wide (full-screen overlays) are left alone. The rear-view mirror's 3D viewport
gets the same squeeze (4 words in constructRearView). Menus and movies stay stretched (they
are drawn straight into the frame buffer). hud.py moves the pods out to the screen edges.
"""
import struct

from . import hitpoints
from .mips import Asm

ASPECTS = {'16:9': 16 / 9, '21:9': 21 / 9, '32:9': 32 / 9}

PAR_SITE, PAR_ORIG = 0x2af828, 0x3c013f40          # lui at,0x3f40 (0.75)
CAVE, CAVE_SIZE = 0x1fdb48, 2080                    # ShArtGui::drawOverlay (dead)

SPRITE_SITE = 0x2c6d1c                              # lw v0,0x20(s2) ; addu a3,a3,v0
FAN_SITE = 0x2c9350                                 # lwc1 f0,0(sp) ; cvt.w.s f3,f0
TEXT_SITE = 0x2baf98                                # addiu sp,sp,-0x130 ; sd ra,0x110(sp)
HUDDRAW_SITE = 0x1341c8                             # ShHUD::draw
MSG_SITES = (0x157550, 0x1575a4)                    # jal ShHUD::drawTextMessage in ShLevel::draw
DIAL_SITES = (0x1435d4, 0x14367c, 0x14375c, 0x143b34, 0x143bdc, 0x143cc4,
              0x14409c, 0x144144, 0x144224, 0x144604, 0x1446ac, 0x144790)   # sll v0,s1,4
MIRROR = {0x1357c0: 0x24620019, 0x1357e4: 0x2442ffe7, 0x1357cc: 0x3c013acc, 0x1357d0: 0x3421cccd}
ORIG = {SPRITE_SITE: 0x8e420020, SPRITE_SITE + 4: 0x00e23821, FAN_SITE: 0xc7a00000, FAN_SITE + 4: 0x460000e4,
        TEXT_SITE: 0x27bdfed0, TEXT_SITE + 4: 0xffbf0110, HUDDRAW_SITE: 0x27bdffe0, HUDDRAW_SITE + 4: 0xffbf0010,
        PAR_SITE: PAR_ORIG, **{a: 0x0c04dd1c for a in MSG_SITES}, **{a: 0x00111100 for a in DIAL_SITES}, **MIRROR}

# functions ShHUD::draw calls
UPD_PIPPERS, DRAW_PIPPERS, UPD_RETICLES, DRAW_RETICLES = 0x13c180, 0x13c0c0, 0x13dee0, 0x13dea8
DRAW_REARVIEW, DRAW_CONSOLE, DRAW_WRONGWAY = 0x134e50, 0x136dc0, 0x1373c8
DRAW_2P, DRAW_NIGHTVISION, DRAW_OVERLAY = 0x13f638, 0x13fef8, 0x140198
DRAW_TEXT_MESSAGE = 0x137470


def _f32(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def squeeze(aspect):
    """s: how much the HUD is narrowed (1 = 4:3)."""
    return (4 / 3) / ASPECTS[aspect] if aspect in ASPECTS else 1.0


def par_word(aspect):
    hi = (_f32(1 / ASPECTS[aspect]) + 0x8000) >> 16
    return 0x3c010000 | hi


def _word(b, va):
    return struct.unpack_from('<I', b, hitpoints.v2o(b, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def _sq(a, reg):
    """reg = (reg - f5) * f4 + f5  (f4 = s, f5 = centre)"""
    a.sub_s(reg, reg, 'f5')
    a.mul_s(reg, reg, 'f4')
    a.add_s(reg, reg, 'f5')


def _cave(s):
    a = Asm(CAVE)
    # data first: G (mode), S (squeeze), C320
    a.label('DATA')
    a.word(0)
    a.word(_f32(s))
    a.word(_f32(320.0))

    def data(reg='t3'):
        a.li(reg, 'DATA')

    # --- vkSprite::build: a3 = x, v0 = w, v1 = x offset <<4; X1 already at 0x10(sp)
    a.label('WS_SPRITE')
    data()
    a.lw('t0', 0, 't3')
    a.addu('t1', 'a3', 'v0')                 # x2
    a.beq('t0', 'zero', 'sp_pass')
    a.slti('t2', 'v0', 640)
    a.beq('t2', 'zero', 'sp_pass')
    a.nop()
    a.lwc1('f4', 4, 't3')
    a.lwc1('f5', 8, 't3')
    a.addiu('t4', 't0', -2)
    a.bne('t4', 'zero', 'sp_sq')
    a.nop()
    a.addu('t5', 'a3', 't1')                 # own centre = (x + x2) / 2
    a.mtc1('t5', 'f5')
    a.cvt_s_w('f5', 'f5')
    a.lui('t6', 0x3f00)
    a.mtc1('t6', 'f6')
    a.mul_s('f5', 'f5', 'f6')
    a.label('sp_sq')
    a.mtc1('a3', 'f6')
    a.cvt_s_w('f6', 'f6')
    _sq(a, 'f6')
    a.cvt_w_s('f6', 'f6')
    a.mfc1('t5', 'f6')
    a.sll('t5', 't5', 4)
    a.addu('t5', 't5', 'v1')
    a.sw('t5', 0x10, 'sp')                   # X1 (the caller's frame)
    a.mtc1('t1', 'f7')
    a.cvt_s_w('f7', 'f7')
    _sq(a, 'f7')
    a.cvt_w_s('f7', 'f7')
    a.mfc1('t1', 'f7')
    a.label('sp_pass')
    a.jr('ra')
    a.move('a3', 't1')                       # caller: sll a3,a3,4 ; addu a3,a3,v1 ; sw a3,0x20(sp)

    # --- vkSpriteTriFan::setRot: corner x floats at 0/0x10/0x20(sp) and f2 (= 0x30(sp))
    a.label('WS_FAN')
    data()
    a.lw('t0', 0, 't3')
    a.beq('t0', 'zero', 'fan_done')
    a.nop()
    a.lwc1('f4', 4, 't3')
    a.lwc1('f5', 8, 't3')
    a.addiu('t4', 't0', -2)
    a.bne('t4', 'zero', 'fan_sq')
    a.nop()
    a.lwc1('f6', 0, 'sp')
    a.lwc1('f7', 0x10, 'sp')
    a.add_s('f6', 'f6', 'f7')
    a.lwc1('f7', 0x20, 'sp')
    a.add_s('f6', 'f6', 'f7')
    a.add_s('f6', 'f6', 'f2')
    a.lui('t6', 0x3e80)                      # 0.25
    a.mtc1('t6', 'f7')
    a.mul_s('f5', 'f6', 'f7')
    a.label('fan_sq')
    for o in (0, 0x10, 0x20):
        a.lwc1('f6', o, 'sp')
        _sq(a, 'f6')
        a.swc1('f6', o, 'sp')
    _sq(a, 'f2')
    a.swc1('f2', 0x30, 'sp')
    a.label('fan_done')
    a.lwc1('f0', 0, 'sp')
    a.jr('ra')
    a.cvt_w_s('f3', 'f0')                    # the two replaced instructions

    # --- vk2dText::drawText(a0 text, a1 string, a2 x, a3 y): squeezed in mode 1 only
    a.label('WS_TEXT')
    data()
    a.lw('t0', 0, 't3')
    a.addiu('t1', 't0', -1)
    a.bne('t1', 'zero', 'WS_TEXT_ORIG')
    a.nop()
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0x10, 'sp')
    a.sd('s0', 0, 'sp')
    a.move('s0', 'a0')
    a.lwc1('f4', 4, 't3')
    a.lwc1('f5', 8, 't3')
    a.lwc1('f6', 0x30, 'a0')
    a.swc1('f6', 0x18, 'sp')
    a.mul_s('f6', 'f6', 'f4')                # scaleX *= s
    a.swc1('f6', 0x30, 'a0')
    a.mtc1('a2', 'f7')
    a.cvt_s_w('f7', 'f7')
    _sq(a, 'f7')
    a.cvt_w_s('f7', 'f7')
    a.jal('WS_TEXT_ORIG')
    a.mfc1('a2', 'f7')
    a.lwc1('f6', 0x18, 'sp')
    a.swc1('f6', 0x30, 's0')                 # scaleX back
    a.ld('s0', 0, 'sp')
    a.ld('ra', 0x10, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)
    a.label('WS_TEXT_ORIG')
    a.addiu('sp', 'sp', -0x130)
    a.j(TEXT_SITE + 8)
    a.sd('ra', 0x110, 'sp')

    # --- ShDial geometry: x in s1 -> v0 = GS x (ShDial is HUD-only: always squeezed)
    a.label('WS_DIAL')
    data()
    a.lwc1('f4', 4, 't3')
    a.lwc1('f5', 8, 't3')
    a.mtc1('s1', 'f6')
    a.cvt_s_w('f6', 'f6')
    _sq(a, 'f6')
    a.cvt_w_s('f6', 'f6')
    a.mfc1('v0', 'f6')
    a.sll('v0', 'v0', 4)
    a.jr('ra')
    a.addiu('v0', 'v0', 0x6c00)              # (the caller's own add ran before the jump)

    # --- ShHUD::draw with the mode switches
    def setg(v):
        data('at')
        if v:
            a.addiu('v0', 'zero', v)
            a.sw('v0', 0, 'at')
        else:
            a.sw('zero', 0, 'at')

    a.label('WS_HUDDRAW')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0x10, 'sp')
    a.sd('s0', 0, 'sp')
    a.move('s0', 'a0')
    setg(2)
    for fn in (UPD_PIPPERS, DRAW_PIPPERS, UPD_RETICLES, DRAW_RETICLES):
        a.jal(fn)
        a.move('a0', 's0')
    setg(1)
    for fn in (DRAW_REARVIEW, DRAW_CONSOLE, DRAW_WRONGWAY):
        a.jal(fn)
        a.move('a0', 's0')
    setg(0)
    a.lw('v1', 0x34, 's0')
    a.addiu('v0', 'zero', 1)
    a.bne('v1', 'v0', 'hd_np')
    a.nop()
    a.jal(DRAW_2P)
    a.move('a0', 's0')
    a.label('hd_np')
    a.jal(DRAW_NIGHTVISION)
    a.move('a0', 's0')
    a.move('a0', 's0')
    a.ld('ra', 0x10, 'sp')
    a.ld('s0', 0, 'sp')
    a.j(DRAW_OVERLAY)
    a.addiu('sp', 'sp', 0x20)

    # --- the objective / mission message (bar + text), drawn by ShLevel::draw
    a.label('WS_MSG')
    a.addiu('sp', 'sp', -0x20)
    a.sd('ra', 0, 'sp')
    setg(1)
    a.jal(DRAW_TEXT_MESSAGE)
    a.nop()
    setg(0)
    a.ld('ra', 0, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x20)
    code = a.assemble()
    assert len(code) <= CAVE_SIZE, len(code)
    return code, a.labels


def check(orig):
    for va, w in ORIG.items():
        if _word(orig, va) != w:
            raise ValueError(f'widescreen: unexpected word at {va:#x}')


def _j(op, target):
    return (op << 26) | ((target >> 2) & 0x3ffffff)


def patch(elf, orig, aspect, hud_squeeze=True):
    """elf with the aspect applied ('' / None = the game's 4:3: elf unchanged)."""
    if aspect not in ASPECTS:
        return elf
    check(orig)
    b = bytearray(elf)
    _put(b, PAR_SITE, par_word(aspect))
    if not hud_squeeze:
        return bytes(b)
    s = squeeze(aspect)
    code, L = _cave(s)
    o = hitpoints.v2o(b, CAVE)
    b[o:o + len(code)] = code
    _put(b, SPRITE_SITE, _j(3, L['WS_SPRITE']))
    _put(b, SPRITE_SITE + 4, ORIG[SPRITE_SITE])          # lw v0,0x20(s2) in the delay slot
    _put(b, FAN_SITE, _j(3, L['WS_FAN']))
    _put(b, FAN_SITE + 4, 0)
    _put(b, TEXT_SITE, _j(2, L['WS_TEXT']))
    _put(b, TEXT_SITE + 4, 0)
    _put(b, HUDDRAW_SITE, _j(2, L['WS_HUDDRAW']))
    _put(b, HUDDRAW_SITE + 4, 0)
    for va in MSG_SITES:
        _put(b, va, _j(3, L['WS_MSG']))
    for va in DIAL_SITES:
        _put(b, va, _j(3, L['WS_DIAL']))
    # the mirror's 3D viewport: left/right = (e0 + 25 + K) * s/640, K = 320 (1 - s) / s
    K = round(320 * (1 - s) / s)
    sv = _f32(s / 640)
    lo = sv & 0xffff
    hi = sv >> 16                            # lui + ori (unsigned): no carry
    _put(b, 0x1357c0, (MIRROR[0x1357c0] & 0xffff0000) | ((25 + K) & 0xffff))
    _put(b, 0x1357e4, (MIRROR[0x1357e4] & 0xffff0000) | ((K - 25) & 0xffff))
    _put(b, 0x1357cc, 0x3c010000 | hi)
    _put(b, 0x1357d0, 0x34210000 | lo)
    return bytes(b)
