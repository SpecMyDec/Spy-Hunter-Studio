"""Paradigm 'vk' engine object streams (.PCK/.VKI/.WTR) used by Spy Hunter (PS2).

A stream is a chain of top-level objects, each starting with the magic
b'e2w\xba' + u32 version (0x030000xx) + u32 kind. kind 1 = stream header
(source path), kind 4 = object: 'vkPlugIns' + u32 ver + u32 count + class
name + u32 ver + u32 0 + object name + class data. Every object's data is
followed by the length-prefixed source path of the next object.
"""
import re, struct

MAGIC = b'e2w\xba'


def rstr(d, p):
    n = struct.unpack_from('<I', d, p)[0]
    return d[p + 4:p + 4 + n - 1].decode('latin1'), p + 4 + n


class Obj:
    __slots__ = ('start', 'end', 'cls', 'name', 'data_off', 'kind')

    def __repr__(self):
        return f'<{self.cls} {self.name!r} @{self.start:x}+{self.end-self.start}>'


def objects(d):
    """Yield top-level Obj records of a vk stream."""
    offs = [m.start() for m in re.finditer(re.escape(MAGIC), d)
            if d[m.start() + 7] == 3 and d[m.start() + 5:m.start() + 7] == b'\0\0'
            and struct.unpack_from('<I', d, m.start() + 8)[0] in (1, 4)]
    for i, o in enumerate(offs):
        ob = Obj()
        ob.start, ob.end = o, (offs[i + 1] if i + 1 < len(offs) else len(d))
        ob.kind = struct.unpack_from('<I', d, o + 8)[0]
        ob.cls = ob.name = ''
        ob.data_off = None
        if ob.kind == 4:
            try:
                _, p = rstr(d, o + 12)          # vkPlugIns
                ver, cnt = struct.unpack_from('<II', d, p); p += 8
                if cnt == 0:
                    ob.cls, p = rstr(d, p)
                    p += 8
                    ob.name, p = rstr(d, p)
                    ob.data_off = p
            except (struct.error, UnicodeDecodeError):
                pass
        yield ob


def trailer_start(d, ob):
    """Offset of the trailing 'next source path' string inside ob (or ob.end)."""
    seg = d[ob.data_off:ob.end]
    for pat in (b'../rom/', b'../', b'rom/'):
        t = seg.rfind(pat)
        if t >= 4:
            n = struct.unpack_from('<I', seg, t - 4)[0]
            if t - 4 + 4 + n == len(seg):
                return ob.data_off + t - 4
    # some trailers are bare names: check u32 len == remaining
    for back in range(5, 200):
        t = len(seg) - back
        if t < 0: break
        n = struct.unpack_from('<I', seg, t)[0]
        if n == back - 4 and seg[-1] == 0:
            return ob.data_off + t
    return ob.end
