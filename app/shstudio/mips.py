"""A small MIPS (R5900 subset) assembler for code patches in the game program.

Used as a Python DSL:  a = Asm(0x120d70); a.addiu('sp', 'sp', -0x40); a.label('x');
a.beq('t0', 'zero', 'x'); a.nop(); ...; code = a.assemble()
Branch and jump targets are labels or absolute addresses. Delay slots are not filled
automatically: write the instruction that goes in the slot (often nop) yourself.
"""
import struct

REGS = {n: i for i, n in enumerate(
    'zero at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 s0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra'.split())}


def _r(name):
    return REGS[name]


def _f(name):
    assert name[0] == 'f', name
    return int(name[1:])


def _imm16(v):
    assert -0x8000 <= v <= 0xffff, hex(v)
    return v & 0xffff


def hi_lo(addr):
    """(hi, lo) so that (hi << 16) + signed(lo) == addr (for lui + addiu / lw)."""
    lo = addr & 0xffff
    if lo >= 0x8000:
        lo -= 0x10000
    return ((addr - lo) >> 16) & 0xffff, lo


def float_hi(x):
    """Upper 16 bits of a float that has no lower bits (lui at, ...; mtc1 at, fN)."""
    b = struct.unpack('<I', struct.pack('<f', x))[0]
    assert b & 0xffff == 0, f'{x} needs more than 16 bits'
    return b >> 16


class Asm:
    def __init__(self, base):
        self.base = base
        self.items = []          # (kind, payload)
        self.labels = {}

    @property
    def pc(self):
        return self.base + 4 * sum(1 for k, _ in self.items if k != 'label')

    def label(self, name):
        assert name not in self.labels, name
        self.labels[name] = self.pc
        self.items.append(('label', name))

    def _emit(self, fn):
        self.items.append(('ins', fn))

    def word(self, w):
        self._emit(lambda pc: w & 0xffffffff)

    def raw(self, data):
        """Bytes (padded with zeros to a whole word) placed here, e.g. strings."""
        data = bytes(data) + bytes(-len(data) % 4)
        for k in range(0, len(data), 4):
            self.word(int.from_bytes(data[k:k + 4], 'little'))

    def addr_word(self, label):
        """A word holding a label's address (for tables)."""
        self._emit(lambda pc: self._target(label, pc))

    # ---------------------------------------------------------------- encoders
    def _R(self, rs, rt, rd, sa, funct):
        self.word((_r(rs) << 21) | (_r(rt) << 16) | (_r(rd) << 11) | (sa << 6) | funct)

    def _I(self, op, rs, rt, imm):
        self.word((op << 26) | (_r(rs) << 21) | (_r(rt) << 16) | _imm16(imm))

    def _target(self, t, pc):
        return self.labels[t] if isinstance(t, str) else t

    def _B(self, op, rs, rt, target):
        def enc(pc):
            off = (self._target(target, pc) - (pc + 4)) >> 2
            assert -0x8000 <= off < 0x8000
            return (op << 26) | (_r(rs) << 21) | (_r(rt) << 16) | (off & 0xffff)
        self._emit(enc)

    def _J(self, op, target):
        self._emit(lambda pc: (op << 26) | ((self._target(target, pc) >> 2) & 0x3ffffff))

    # integer
    def nop(self): self.word(0)
    def addu(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x21)
    def subu(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x23)
    def and_(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x24)
    def or_(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x25)
    def slt(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x2a)
    def sltu(self, rd, rs, rt): self._R(rs, rt, rd, 0, 0x2b)
    def sll(self, rd, rt, sa): self._R('zero', rt, rd, sa, 0)
    def srl(self, rd, rt, sa): self._R('zero', rt, rd, sa, 2)
    def srlv(self, rd, rt, rs): self._R(rs, rt, rd, 0, 6)
    def move(self, rd, rs): self.addu(rd, rs, 'zero')
    def jr(self, rs): self._R(rs, 'zero', 'zero', 0, 8)
    def jalr(self, rs): self._R(rs, 'zero', 'ra', 0, 9)
    def addiu(self, rt, rs, imm): self._I(0x09, rs, rt, imm)
    def slti(self, rt, rs, imm): self._I(0x0a, rs, rt, imm)
    def sltiu(self, rt, rs, imm): self._I(0x0b, rs, rt, imm)
    def andi(self, rt, rs, imm): self._I(0x0c, rs, rt, imm)
    def ori(self, rt, rs, imm): self._I(0x0d, rs, rt, imm)
    def xori(self, rt, rs, imm): self._I(0x0e, rs, rt, imm)
    def lui(self, rt, imm): self._I(0x0f, 'zero', rt, imm)
    def lh(self, rt, off, base): self._I(0x21, base, rt, off)
    def lw(self, rt, off, base): self._I(0x23, base, rt, off)
    def lbu(self, rt, off, base): self._I(0x24, base, rt, off)
    def lhu(self, rt, off, base): self._I(0x25, base, rt, off)
    def sb(self, rt, off, base): self._I(0x28, base, rt, off)
    def sw(self, rt, off, base): self._I(0x2b, base, rt, off)
    def ld(self, rt, off, base): self._I(0x37, base, rt, off)
    def sd(self, rt, off, base): self._I(0x3f, base, rt, off)
    def beq(self, rs, rt, t): self._B(0x04, rs, rt, t)
    def bne(self, rs, rt, t): self._B(0x05, rs, rt, t)
    def b(self, t): self.beq('zero', 'zero', t)
    def j(self, t): self._J(0x02, t)
    def jal(self, t): self._J(0x03, t)

    def li(self, rt, addr):
        """rt = 32-bit constant or a label's address (two instructions)."""
        if isinstance(addr, str):
            r = _r(rt)
            self._emit(lambda pc: (0x0f << 26) | (r << 16) | hi_lo(self.labels[addr])[0])
            self._emit(lambda pc: (0x09 << 26) | (r << 21) | (r << 16) | (hi_lo(self.labels[addr])[1] & 0xffff))
            return
        hi, lo = hi_lo(addr)
        self.lui(rt, hi)
        self.addiu(rt, rt, lo)

    # floating point (COP1, single)
    def _F(self, fmt, ft, fs, fd, funct):
        self.word((0x11 << 26) | (fmt << 21) | (ft << 16) | (fs << 11) | (fd << 6) | funct)

    def lwc1(self, ft, off, base): self.word((0x31 << 26) | (_r(base) << 21) | (_f(ft) << 16) | _imm16(off))
    def swc1(self, ft, off, base): self.word((0x39 << 26) | (_r(base) << 21) | (_f(ft) << 16) | _imm16(off))
    def mtc1(self, rt, fs): self.word((0x11 << 26) | (0x04 << 21) | (_r(rt) << 16) | (_f(fs) << 11))
    def mfc1(self, rt, fs): self.word((0x11 << 26) | (0x00 << 21) | (_r(rt) << 16) | (_f(fs) << 11))
    def add_s(self, fd, fs, ft): self._F(0x10, _f(ft), _f(fs), _f(fd), 0)
    def sub_s(self, fd, fs, ft): self._F(0x10, _f(ft), _f(fs), _f(fd), 1)
    def mul_s(self, fd, fs, ft): self._F(0x10, _f(ft), _f(fs), _f(fd), 2)
    def mov_s(self, fd, fs): self._F(0x10, 0, _f(fs), _f(fd), 6)
    def neg_s(self, fd, fs): self._F(0x10, 0, _f(fs), _f(fd), 7)
    def cvt_s_w(self, fd, fs): self._F(0x14, 0, _f(fs), _f(fd), 0x20)
    def cvt_w_s(self, fd, fs): self._F(0x10, 0, _f(fs), _f(fd), 0x24)   # truncates on the R5900
    def c_lt_s(self, fs, ft): self._F(0x10, _f(ft), _f(fs), 0, 0x34)
    def c_eq_s(self, fs, ft): self._F(0x10, _f(ft), _f(fs), 0, 0x32)

    def bc1t(self, t):
        def enc(pc):
            off = (self._target(t, pc) - (pc + 4)) >> 2
            return (0x11 << 26) | (0x08 << 21) | (1 << 16) | (off & 0xffff)
        self._emit(enc)

    def bc1f(self, t):
        def enc(pc):
            off = (self._target(t, pc) - (pc + 4)) >> 2
            return (0x11 << 26) | (0x08 << 21) | (0 << 16) | (off & 0xffff)
        self._emit(enc)

    def lif(self, fd, x, tmp='at'):
        """fd = float constant whose low 16 bits are zero."""
        self.lui(tmp, float_hi(x))
        self.mtc1(tmp, fd)

    # ---------------------------------------------------------------- output
    def assemble(self):
        out = []
        pc = self.base
        for kind, p in self.items:
            if kind == 'label':
                continue
            out.append(p(pc))
            pc += 4
        return struct.pack(f'<{len(out)}I', *out)
