"""The 2D HUD patch shared by the widescreen squeeze and the HUD editor's scale / rotate
(research/hud_transform.md, research/widescreen.md).

Cave A (ShArtGui::drawOverlay) holds the draw-time hooks: POST at the end of vkSprite::build
(recomputes the sprite's corners: per-piece affine, then the widescreen squeeze; rotated
pieces are re-emitted as a 4-vertex triangle strip), vkSpriteTriFan::setRot, vk2dText::drawText,
the 12 ShDial vertex sites, a copy of ShHUD::draw (mode word G, the 1-player ShHUD pointer for
the piece lookup) and the objective message. Cave B (ShLoadLevel::saveObjects, dead) holds the
data: G, S, the per-slot affines, the ShHUD field table that tells which piece a sprite is,
the text call sites, XF / LOOKUP, and - only when a piece rotates - ALLOC / HUDNEW, which give
the HUD's sprites a 0x80-byte packet (marked) while the ShHUD constructor runs. A sprite is
only turned into a strip when its packet carries the mark.
"""
import struct

from . import hitpoints
from .mips import Asm, REGS

CAVE_A, CAVE_A_SIZE = 0x1fdb48, 2080        # ShArtGui::drawOverlay (widescreen cave, dead)
CAVE_B, CAVE_B_SIZE = 0x1638e0, 1436        # ShLoadLevel::saveObjects (dead, unused by the app)

# ---- hook sites: (vaddr, original word)
SITES = {
    # vkSprite::build epilogue: ld ra,0x70(sp) ; ld s2,0x60(sp)  -> j POST ; nop
    0x2c6fa4: 0xdfbf0070, 0x2c6fa8: 0xdfb20060,
    # vkSprite::build: jal mallocAlign (packet 0x50) -> jal ALLOC  (only when a piece rotates)
    0x2c6d7c: 0x0c0a0cd2, 0x2c6d80: 0x24050050,
    # ShPlayer::init: jal ShHUD ctor -> jal HUDNEW (only when a piece rotates)
    0x1bb2ec: 0x0c04d18c, 0x1bb2f0: 0x00000000,
    # constructConsole 1P ShDial ctors (turbo +0x2e8, damage +0x2ec) -> jal DIALW_*
    0x139dd8: 0x0c050c62, 0x139e50: 0x0c050c62,
    # unchanged widescreen sites (setRot, drawText, ShHUD::draw, ShLevel::draw, 12 dial sites)
    0x2c9350: 0xc7a00000, 0x2c9354: 0x460000e4,
    0x2baf98: 0x27bdfed0, 0x2baf9c: 0xffbf0110,
    0x1341c8: 0x27bdffe0, 0x1341cc: 0xffbf0010,
    0x157550: 0x0c04dd1c, 0x1575a4: 0x0c04dd1c,
    **{a: 0x00111100 for a in (0x1435d4, 0x14367c, 0x14375c, 0x143b34, 0x143bdc, 0x143cc4,
                               0x14409c, 0x144144, 0x144224, 0x144604, 0x1446ac, 0x144790)},
    # the vkSprite fields and the HUD text call sites (return addresses) used as keys
}
TEXT_RA = {'message': 0x13767c, 'time': 0x1378a4, 'msn': 0x1378d4,
           'speed': 0x137924, 'mph': 0x137948}
TEXT_JAL = {k: v - 8 for k, v in TEXT_RA.items()}

# slots (pre-composed affine per element class)
SLOTS = ['lpod', 'rpod', 'health', 'defensive', 'time', 'turbo', 'offensive', 'speed', 'message', 'wrongway']
SLOT_SIZE = 36                               # a b c d e f tsx tsy (floats) + flags (bit0 = strip)
# ShHUD sprite / trifan fields: (first field offset, count, slot)
SPRTAB = [(0x15c, 2, 'lpod'), (0x164, 2, 'rpod'),
          (0x16c, 1, 'health'), (0x190, 1, 'health'),
          (0x170, 1, 'turbo'), (0x18c, 1, 'turbo'),
          (0x174, 1, 'time'), (0x184, 1, 'time'),
          (0x178, 1, 'speed'), (0x188, 1, 'speed'),
          (0x17c, 1, 'offensive'), (0x1e0, 20, 'offensive'), (0x230, 8, 'offensive'),
          (0x180, 1, 'defensive'), (0x258, 20, 'defensive'), (0x2a8, 3, 'defensive'),
          (0x2d0, 2, 'message'), (0x2e0, 2, 'wrongway'),
          (0x2cc, 1, 'message'), (0x2dc, 1, 'wrongway')]   # the last two: vk2dText objects
TEXTTAB = [(TEXT_RA['time'], 'time'), (TEXT_RA['msn'], 'time'), (TEXT_RA['speed'], 'speed'),
           (TEXT_RA['mph'], 'speed')]       # message / WRONG WAY: by their own vk2dText (SPRTAB)
DIALS = {0x139dd8: 'turbo', 0x139e50: 'health'}

SPRTAB_OFF = 32 + 10 * 36
TEXTTAB_OFF = SPRTAB_OFF + 4 * (20 + 1)
SPRITE_BUILD_RET = 0x2c6fac
MAGIC = 0x5A7C0DE5
MALLOC_ALIGN, SHHUD_CTOR, SHDIAL_CTOR = 0x283348, 0x134630, 0x143188
TEXT_SITE = 0x2baf98
UPD_PIPPERS, DRAW_PIPPERS, UPD_RETICLES, DRAW_RETICLES = 0x13c180, 0x13c0c0, 0x13dee0, 0x13dea8
DRAW_REARVIEW, DRAW_CONSOLE, DRAW_WRONGWAY = 0x134e50, 0x136dc0, 0x1373c8
DRAW_2P, DRAW_NIGHTVISION, DRAW_OVERLAY = 0x13f638, 0x13fef8, 0x140198
DRAW_TEXT_MESSAGE = 0x137470


def f32(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def sh(a, rt, off, base):                    # mips.py has no sh
    a.word(0xA4000000 | REGS[base] << 21 | REGS[rt] << 16 | (off & 0xffff))


def build(s=0.75, slots=None):
    """slots: {name: (a,b,c,d,e,f,tsx,tsy,strip)}; missing = identity."""
    slots = slots or {}
    A = Asm(CAVE_A)
    B = Asm(CAVE_B)

    # ================= cave B: data, tables, XF, LOOKUP
    D = {}
    B.label('DATA')
    B.word(0)                                # +0  G (mode)
    B.word(f32(s))                           # +4  S
    B.word(f32(320.0))                       # +8  C320
    B.word(0)                                # +12 HUDPTR (ShHUD, 1P only; 0 = no piece lookup)
    B.word(0)                                # +16 DIALREC (slot record during a 1P dial ctor)
    B.word(0)                                # +20 BIG (1 while the ShHUD ctor runs)
    B.word(f32(1728.0))                      # +24 GS x offset (2048 - 320)
    B.word(f32(448.0))                       # +28
    B.label('SLOTS')
    for n in SLOTS:
        v = slots.get(n, (1, 0, 0, 0, 1, 0, 1, 1, 0))
        for x in v[:8]:
            B.word(f32(x))
        B.word(v[8])
    B.label('SPRTAB')
    for off, cnt, sl in SPRTAB:
        B.word(off | cnt << 16 | SLOTS.index(sl) << 24)
    B.word(0)
    B.label('TEXTTAB')
    for ra, sl in TEXTTAB:
        B.word(ra)
        B.word(SLOTS.index(sl))
    B.word(0)

    def data(asm, reg='t3'):
        asm.li(reg, 'DATA') if asm is B else asm.li(reg, CAVE_B)

    # XF: (f6,f7) -> affine of the slot record t8 (0 = identity). leaf; uses f8-f10.
    B.label('XF')
    B.beq('t8', 'zero', 'xf_ret')
    B.nop()
    B.lwc1('f8', 0, 't8'); B.mul_s('f9', 'f8', 'f6')
    B.lwc1('f8', 4, 't8'); B.mul_s('f10', 'f8', 'f7'); B.add_s('f9', 'f9', 'f10')
    B.lwc1('f8', 8, 't8'); B.add_s('f9', 'f9', 'f8')
    B.lwc1('f8', 12, 't8'); B.mul_s('f10', 'f8', 'f6')
    B.lwc1('f8', 16, 't8'); B.mul_s('f8', 'f8', 'f7'); B.add_s('f10', 'f10', 'f8')
    B.lwc1('f8', 20, 't8'); B.add_s('f7', 'f10', 'f8')
    B.mov_s('f6', 'f9')
    B.label('xf_ret')
    B.jr('ra')
    B.nop()

    # LOOKUP: t9 = sprite/trifan/text object -> t8 = slot record or 0. leaf; uses t0-t6.
    B.label('LOOKUP')
    B.li('t3', 'DATA')
    B.lw('t0', 12, 't3')                     # HUDPTR
    B.beq('t0', 'zero', 'lk_ret')
    B.move('t8', 'zero')
    B.lw('t1', 0, 't3')                      # G
    B.beq('t1', 'zero', 'lk_ret')
    B.addiu('t1', 't3', SPRTAB_OFF)
    B.label('lk_next')
    B.lw('t2', 0, 't1')
    B.beq('t2', 'zero', 'lk_ret')
    B.andi('t4', 't2', 0xffff)               # first field offset
    B.addu('t4', 't4', 't0')                 # &field
    B.srl('t5', 't2', 16)
    B.andi('t5', 't5', 0xff)                 # count
    B.label('lk_in')
    B.lw('t6', 0, 't4')
    B.beq('t6', 't9', 'lk_hit')
    B.addiu('t5', 't5', -1)
    B.bne('t5', 'zero', 'lk_in')
    B.addiu('t4', 't4', 4)
    B.b('lk_next')
    B.addiu('t1', 't1', 4)
    B.label('lk_hit')
    B.srl('t5', 't2', 24)                    # slot
    B.sll('t6', 't5', 5)
    B.sll('t5', 't5', 2)
    B.addu('t6', 't6', 't5')                 # slot * 36
    B.addu('t8', 't3', 't6')
    B.addiu('t8', 't8', 32)                  # SLOTS = DATA + 32
    B.label('lk_ret')
    B.jr('ra')
    B.nop()

    # ALLOC (vkSprite packet: 0x70 while the ShHUD ctor runs)
    B.label('ALLOC')
    B.li('at', 'DATA')
    B.lw('t9', 20, 'at')
    B.beq('t9', 'zero', 'al_go')
    B.nop()
    B.addiu('sp', 'sp', -0x10)
    B.sd('ra', 0, 'sp')
    B.jal(MALLOC_ALIGN)
    B.addiu('a1', 'zero', 0x80)
    B.li('t9', MAGIC)
    B.sw('t9', 0x7c, 'v0')                  # the mark (memset in build clears only 0x50)
    B.ld('ra', 0, 'sp')
    B.jr('ra')
    B.addiu('sp', 'sp', 0x10)
    B.label('al_go')
    B.j(MALLOC_ALIGN)
    B.nop()

    B.label('HUDNEW')
    B.addiu('sp', 'sp', -0x10); B.sd('ra', 0, 'sp')
    B.li('at', 'DATA'); B.addiu('t9', 'zero', 1); B.sw('t9', 20, 'at')
    B.jal(SHHUD_CTOR); B.nop()
    B.li('at', 'DATA'); B.sw('zero', 20, 'at')
    B.ld('ra', 0, 'sp'); B.jr('ra'); B.addiu('sp', 'sp', 0x10)

    B.label('DIALW')                         # t9 = slot record
    B.addiu('sp', 'sp', -0x10); B.sd('ra', 0, 'sp')
    B.li('at', 'DATA'); B.sw('t9', 16, 'at')
    B.jal(SHDIAL_CTOR); B.nop()
    B.li('at', 'DATA'); B.sw('zero', 16, 'at')
    B.ld('ra', 0, 'sp'); B.jr('ra'); B.addiu('sp', 'sp', 0x10)
    for site, sl in DIALS.items():
        B.label(f'DIALW_{site:x}')
        rec = CAVE_B + 32 + SLOTS.index(sl) * SLOT_SIZE
        B.li('t9', rec)
        B.j('DIALW')
        B.nop()

    cb = B.assemble()
    LB = B.labels
    assert LB['SPRTAB'] == CAVE_B + SPRTAB_OFF and LB['TEXTTAB'] == CAVE_B + TEXTTAB_OFF

    # ================= cave A: the widescreen hooks, extended
    def DB(reg):
        A.li(reg, CAVE_B)

    # POST (vkSprite::build epilogue, reached by j): s1 packet, s2 sprite, sp = build frame
    A.label('POST')
    A.li('t3', CAVE_B)
    A.lw('t0', 0, 't3')
    A.beq('t0', 'zero', 'p_out')
    A.lw('a2', 0x20, 's2')                   # w
    A.slti('t1', 'a2', 640)
    A.beq('t1', 'zero', 'p_out')
    A.nop()
    A.jal(LB['LOOKUP'])
    A.move('t9', 's2')
    A.li('t3', CAVE_B)
    A.lw('a0', 0x18, 's2'); A.mtc1('a0', 'f0'); A.cvt_s_w('f0', 'f0')          # x1
    A.addu('a0', 'a0', 'a2'); A.mtc1('a0', 'f2'); A.cvt_s_w('f2', 'f2')        # x2
    A.lw('a1', 0x1c, 's2'); A.mtc1('a1', 'f1'); A.cvt_s_w('f1', 'f1')          # y1
    A.lw('a3', 0x24, 's2'); A.addu('a1', 'a1', 'a3')
    A.mtc1('a1', 'f3'); A.cvt_s_w('f3', 'f3')                                   # y2
    # the 4 corners -> sp+0x00..0x1f (TL TR BL BR), each through XF
    for i, (fx, fy) in enumerate((('f0', 'f1'), ('f2', 'f1'), ('f0', 'f3'), ('f2', 'f3'))):
        A.mov_s('f6', fx); A.jal(LB['XF']); A.mov_s('f7', fy)
        A.swc1('f6', 8 * i, 'sp'); A.swc1('f7', 8 * i + 4, 'sp')
    # squeeze x about 320 (G=1) or about the corners' mean (G=2)
    A.lwc1('f4', 4, 't3'); A.lwc1('f5', 8, 't3')
    A.lw('t0', 0, 't3')
    A.addiu('t4', 't0', -2)
    A.bne('t4', 'zero', 'p_sq')
    A.nop()
    A.lwc1('f5', 0, 'sp'); A.lwc1('f8', 8, 'sp'); A.add_s('f5', 'f5', 'f8')
    A.lwc1('f8', 16, 'sp'); A.add_s('f5', 'f5', 'f8'); A.lwc1('f8', 24, 'sp'); A.add_s('f5', 'f5', 'f8')
    A.lui('t6', 0x3e80); A.mtc1('t6', 'f8'); A.mul_s('f5', 'f5', 'f8')
    A.label('p_sq')
    # window offsets (4096 - W)/2, (4096 - H)/2 as floats, *16 later
    A.lh('t1', 0x58, 's2'); A.addiu('t2', 'zero', 4096); A.subu('t1', 't2', 't1'); A.srl('t1', 't1', 1)
    A.mtc1('t1', 'f10'); A.cvt_s_w('f10', 'f10')
    A.lh('t1', 0x5a, 's2'); A.subu('t1', 't2', 't1'); A.srl('t1', 't1', 1)
    A.mtc1('t1', 'f11'); A.cvt_s_w('f11', 'f11')
    A.lui('t6', 0x4180); A.mtc1('t6', 'f9')                                     # 16.0
    # each corner -> GS word (X | Y<<16) in sp+0x40..0x4f (scratch: build frame +0x30..+0x3f is free)
    for i in range(4):
        A.lwc1('f6', 8 * i, 'sp')
        A.sub_s('f6', 'f6', 'f5'); A.mul_s('f6', 'f6', 'f4'); A.add_s('f6', 'f6', 'f5')
        A.add_s('f6', 'f6', 'f10'); A.mul_s('f6', 'f6', 'f9'); A.cvt_w_s('f6', 'f6'); A.mfc1('t0', 'f6')
        A.lwc1('f7', 8 * i + 4, 'sp')
        A.add_s('f7', 'f7', 'f11'); A.mul_s('f7', 'f7', 'f9'); A.cvt_w_s('f7', 'f7'); A.mfc1('t1', 'f7')
        A.andi('t0', 't0', 0xffff); A.sll('t1', 't1', 16); A.or_('t0', 't0', 't1')
        A.sw('t0', 8 * i, 'sp')                                                   # reuse the slot
    # strip?
    A.beq('t8', 'zero', 'p_spr')
    A.nop()
    A.lw('t9', 32, 't8')
    A.andi('t9', 't9', 1)
    A.beq('t9', 'zero', 'p_spr')
    A.nop()
    A.lw('t9', 0x7c, 's1')                  # a big (marked) packet?
    A.li('t2', MAGIC)
    A.beq('t9', 't2', 'p_strip')
    A.nop()
    A.label('p_spr')                         # axis aligned: TL and BR into the SPRITE packet
    A.lw('t0', 0, 'sp'); A.sw('t0', 0x38, 's1')
    A.lw('t0', 24, 'sp'); A.b('p_out'); A.sw('t0', 0x48, 's1')
    A.label('p_strip')                       # 4-vertex triangle strip, 0x70-byte packet
    A.addiu('t0', 'zero', 6); sh(A, 't0', 0, 's1')                              # DMA QWC 6
    A.lui('t0', 0x5000); A.ori('t0', 't0', 6); A.sw('t0', 0xc, 's1')           # DIRECT 6
    A.lui('t0', 0xa400); A.sw('t0', 0x14, 's1')                                 # NREG 10, FLG REGLIST
    A.lui('t0', 0x5353); A.ori('t0', 't0', 0x5310); A.sw('t0', 0x18, 's1')
    A.addiu('t0', 'zero', 0x53); A.sw('t0', 0x1c, 's1')
    A.lw('t0', 0x20, 's1'); A.addiu('t0', 't0', -2); A.sw('t0', 0x20, 's1')    # SPRITE(6) -> TRISTRIP(4)
    A.lw('t7', 0x3c, 's1')                                                      # Z
    A.lhu('t4', 0x2c, 's2'); A.lhu('t5', 0x2e, 's2')                           # u0 u1
    A.lhu('t1', 0x30, 's2'); A.sll('t1', 't1', 16)                              # v0<<16
    A.lhu('t2', 0x32, 's2'); A.sll('t2', 't2', 16)                              # v1<<16
    for i, (u, v) in enumerate((('t4', 't1'), ('t5', 't1'), ('t4', 't2'), ('t5', 't2'))):
        A.or_('t0', u, v); A.sw('t0', 0x30 + 16 * i, 's1'); A.sw('zero', 0x34 + 16 * i, 's1')
        A.lw('t0', 8 * i, 'sp'); A.sw('t0', 0x38 + 16 * i, 's1'); A.sw('t7', 0x3c + 16 * i, 's1')
    A.label('p_out')
    A.ld('ra', 0x70, 'sp')
    A.ld('s2', 0x60, 'sp')
    A.j(SPRITE_BUILD_RET)
    A.nop()

    # vkSpriteTriFan::setRot (jal at 0x2c9350): corners at sp+0/0x10/0x20/0x30 (x) +4 (y); f2/f1 = corner 4
    A.label('WS_FAN')
    A.move('t7', 'ra')
    DB('t3')
    A.lw('t0', 0, 't3')
    A.beq('t0', 'zero', 'fan_done')
    A.nop()
    A.jal(LB['LOOKUP'])
    A.move('t9', 's0')
    for o in (0, 0x10, 0x20, 0x30):
        A.lwc1('f6', o, 'sp'); A.jal(LB['XF']); A.lwc1('f7', o + 4, 'sp')
        A.swc1('f6', o, 'sp'); A.swc1('f7', o + 4, 'sp')
    DB('t3')
    A.lwc1('f4', 4, 't3'); A.lwc1('f5', 8, 't3')
    A.lw('t0', 0, 't3')
    A.addiu('t4', 't0', -2)
    A.bne('t4', 'zero', 'fan_sq')
    A.nop()
    A.lwc1('f6', 0, 'sp'); A.lwc1('f7', 0x10, 'sp'); A.add_s('f6', 'f6', 'f7')
    A.lwc1('f7', 0x20, 'sp'); A.add_s('f6', 'f6', 'f7'); A.lwc1('f7', 0x30, 'sp'); A.add_s('f6', 'f6', 'f7')
    A.lui('t6', 0x3e80); A.mtc1('t6', 'f7'); A.mul_s('f5', 'f6', 'f7')
    A.label('fan_sq')
    for o in (0, 0x10, 0x20, 0x30):
        A.lwc1('f6', o, 'sp')
        A.sub_s('f6', 'f6', 'f5'); A.mul_s('f6', 'f6', 'f4'); A.add_s('f6', 'f6', 'f5')
        A.swc1('f6', o, 'sp')
    A.lwc1('f2', 0x30, 'sp')
    A.lwc1('f1', 0x34, 'sp')
    A.label('fan_done')
    A.lwc1('f0', 0, 'sp')
    A.move('ra', 't7')
    A.jr('ra')
    A.cvt_w_s('f3', 'f0')

    # vk2dText::drawText (j at 0x2baf98): a0 text, a1 string, a2 x, a3 y-up; ra = caller
    A.label('WS_TEXT')
    DB('t3')
    A.lw('t0', 0, 't3')
    A.addiu('t1', 't0', -1)
    A.bne('t1', 'zero', 'WS_TEXT_ORIG')
    A.nop()
    A.addiu('sp', 'sp', -0x30)
    A.sd('ra', 0x10, 'sp')
    A.sd('s0', 0, 'sp')
    A.move('s0', 'a0')
    A.lwc1('f6', 0x30, 'a0'); A.swc1('f6', 0x18, 'sp')
    A.lwc1('f6', 0x34, 'a0'); A.swc1('f6', 0x1c, 'sp')
    # slot by return address (1P only)
    A.move('t8', 'zero')
    A.lw('t0', 12, 't3')
    A.beq('t0', 'zero', 'tx_xf')
    A.addiu('t1', 't3', TEXTTAB_OFF)
    A.label('tx_lp')
    A.lw('t2', 0, 't1')
    A.beq('t2', 'zero', 'tx_obj')
    A.nop()
    A.bne('t2', 'ra', 'tx_lp')
    A.addiu('t1', 't1', 8)
    A.lw('t5', -4, 't1')
    A.sll('t6', 't5', 5); A.sll('t5', 't5', 2); A.addu('t6', 't6', 't5')
    A.addu('t8', 't3', 't6'); A.b('tx_sc'); A.addiu('t8', 't8', 32)
    A.label('tx_obj')
    A.jal(LB['LOOKUP']); A.move('t9', 's0')                                    # message / WRONG WAY text
    A.move('a0', 's0')
    A.beq('t8', 'zero', 'tx_xf'); A.nop()
    A.label('tx_sc')
    A.lwc1('f6', 24, 't8'); A.lwc1('f7', 0x30, 'a0'); A.mul_s('f7', 'f7', 'f6'); A.swc1('f7', 0x30, 'a0')
    A.lwc1('f6', 28, 't8'); A.lwc1('f7', 0x34, 'a0'); A.mul_s('f7', 'f7', 'f6'); A.swc1('f7', 0x34, 'a0')
    A.label('tx_xf')
    A.mtc1('a2', 'f6'); A.cvt_s_w('f6', 'f6')
    A.lwc1('f8', 28, 't3')                   # 448.0
    A.mtc1('a3', 'f7'); A.cvt_s_w('f7', 'f7'); A.sub_s('f7', 'f8', 'f7')         # y down
    A.jal(LB['XF']); A.nop()
    A.lwc1('f8', 28, 't3'); A.sub_s('f7', 'f8', 'f7')
    A.cvt_w_s('f7', 'f7'); A.mfc1('a3', 'f7')
    A.lwc1('f4', 4, 't3'); A.lwc1('f5', 8, 't3')
    A.lwc1('f8', 0x30, 's0'); A.mul_s('f8', 'f8', 'f4'); A.swc1('f8', 0x30, 's0')  # scaleX *= s
    A.sub_s('f6', 'f6', 'f5'); A.mul_s('f6', 'f6', 'f4'); A.add_s('f6', 'f6', 'f5')
    A.cvt_w_s('f6', 'f6')
    A.jal('WS_TEXT_ORIG')
    A.mfc1('a2', 'f6')
    A.lwc1('f6', 0x18, 'sp'); A.swc1('f6', 0x30, 's0')
    A.lwc1('f6', 0x1c, 'sp'); A.swc1('f6', 0x34, 's0')
    A.ld('s0', 0, 'sp')
    A.ld('ra', 0x10, 'sp')
    A.jr('ra')
    A.addiu('sp', 'sp', 0x30)
    A.label('WS_TEXT_ORIG')
    A.addiu('sp', 'sp', -0x130)
    A.j(TEXT_SITE + 8)
    A.sd('ra', 0x110, 'sp')

    # ShDial geometry (jal at the 12 sites): s1 = vertex x, a0 = vertex y (dead after its use)
    A.label('WS_DIAL')
    A.move('t7', 'ra')
    DB('t3')
    A.lw('t8', 16, 't3')                     # DIALREC (0 = identity)
    A.mtc1('s1', 'f6'); A.cvt_s_w('f6', 'f6')
    A.mtc1('a0', 'f7')
    A.jal(LB['XF'])
    A.cvt_s_w('f7', 'f7')
    A.cvt_w_s('f7', 'f7'); A.mfc1('a0', 'f7')                                   # y' (the caller converts it)
    A.lwc1('f4', 4, 't3'); A.lwc1('f5', 8, 't3')
    A.sub_s('f6', 'f6', 'f5'); A.mul_s('f6', 'f6', 'f4'); A.add_s('f6', 'f6', 'f5')
    A.lwc1('f8', 24, 't3'); A.add_s('f6', 'f6', 'f8')                           # + 1728
    A.lui('t6', 0x4180); A.mtc1('t6', 'f8'); A.mul_s('f6', 'f6', 'f8')          # * 16 (subpixel x)
    A.cvt_w_s('f6', 'f6'); A.mfc1('v0', 'f6')
    A.move('ra', 't7')
    A.jr('ra')
    A.nop()

    def setg(v):
        A.li('at', CAVE_B)
        if v:
            A.addiu('v0', 'zero', v)
            A.sw('v0', 0, 'at')
        else:
            A.sw('zero', 0, 'at')

    A.label('WS_HUDDRAW')
    A.addiu('sp', 'sp', -0x20)
    A.sd('ra', 0x10, 'sp')
    A.sd('s0', 0, 'sp')
    A.move('s0', 'a0')
    A.lw('v1', 0x34, 's0'); A.li('at', CAVE_B); A.move('v0', 's0')
    A.beq('v1', 'zero', 'hd_p'); A.nop(); A.move('v0', 'zero')
    A.label('hd_p'); A.sw('v0', 12, 'at')
    setg(2)
    for fn in (UPD_PIPPERS, DRAW_PIPPERS, UPD_RETICLES, DRAW_RETICLES):
        A.jal(fn); A.move('a0', 's0')
    setg(1)
    for fn in (DRAW_REARVIEW, DRAW_CONSOLE, DRAW_WRONGWAY):
        A.jal(fn); A.move('a0', 's0')
    setg(0)
    A.lw('v1', 0x34, 's0'); A.addiu('v0', 'zero', 1); A.bne('v1', 'v0', 'hd_np'); A.nop()
    A.jal(DRAW_2P); A.move('a0', 's0')
    A.label('hd_np')
    A.jal(DRAW_NIGHTVISION); A.move('a0', 's0')
    A.move('a0', 's0'); A.ld('ra', 0x10, 'sp'); A.ld('s0', 0, 'sp')
    A.j(DRAW_OVERLAY); A.addiu('sp', 'sp', 0x20)

    A.label('WS_MSG')                        # a0 = ShHUD
    A.addiu('sp', 'sp', -0x20); A.sd('ra', 0, 'sp'); A.sd('s0', 8, 'sp'); A.move('s0', 'a0')
    A.lw('v1', 0x34, 's0'); A.li('at', CAVE_B); A.move('v0', 's0')
    A.beq('v1', 'zero', 'ms_p'); A.nop(); A.move('v0', 'zero')
    A.label('ms_p'); A.sw('v0', 12, 'at')
    setg(1)
    A.jal(DRAW_TEXT_MESSAGE); A.move('a0', 's0')
    setg(0)
    A.ld('s0', 8, 'sp'); A.ld('ra', 0, 'sp'); A.jr('ra'); A.addiu('sp', 'sp', 0x20)
    ca = A.assemble()
    return A, B, ca, cb




def _word(b, va):
    return struct.unpack_from('<I', b, hitpoints.v2o(b, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def _j(op, target):
    return (op << 26) | ((target >> 2) & 0x3ffffff)


def check(orig):
    for va, w in SITES.items():
        if _word(orig, va) != w:
            raise ValueError(f'HUD 2D patch: unexpected word at {va:#x}')


def identity_slot():
    return (1, 0, 0, 0, 1, 0, 1, 1, 0)


def apply(elf, orig, s=1.0, slots=None):
    """elf with the 2D hooks: s = widescreen squeeze (1 = none), slots = {slot: (a, b, c, d,
    e, f, text sx, text sy, strip)}. The rotate-only parts (bigger sprite packets) are put
    in only when a slot needs a strip."""
    check(orig)
    slots = {k: tuple(v) for k, v in (slots or {}).items() if k in SLOTS}
    strip = any(v[8] for v in slots.values())
    A, B, ca, cb = build(s, slots)
    b = bytearray(elf)
    for base, code in ((CAVE_A, ca), (CAVE_B, cb)):
        o = hitpoints.v2o(b, base)
        b[o:o + len(code)] = code
    LA, LB = A.labels, B.labels
    _put(b, 0x2c6fa4, _j(2, LA['POST']))
    _put(b, 0x2c6fa8, 0)
    _put(b, 0x2c9350, _j(3, LA['WS_FAN']))
    _put(b, 0x2c9354, 0)
    _put(b, TEXT_SITE, _j(2, LA['WS_TEXT']))
    _put(b, TEXT_SITE + 4, 0)
    _put(b, 0x1341c8, _j(2, LA['WS_HUDDRAW']))
    _put(b, 0x1341cc, 0)
    for va in (0x157550, 0x1575a4):
        _put(b, va, _j(3, LA['WS_MSG']))
    for va in (0x1435d4, 0x14367c, 0x14375c, 0x143b34, 0x143bdc, 0x143cc4,
               0x14409c, 0x144144, 0x144224, 0x144604, 0x1446ac, 0x144790):
        _put(b, va, _j(3, LA['WS_DIAL']))
    for site in DIALS:
        _put(b, site, _j(3, LB[f'DIALW_{site:x}']))
    if strip:
        _put(b, 0x2c6d7c, _j(3, LB['ALLOC']))
        _put(b, 0x1bb2ec, _j(3, LB['HUDNEW']))
    return bytes(b)
