"""vkJointAnimation (*.vkanim): keyframe animation of named vkTransform nodes.

Layout of the class data (after the object/class headers):
    u8 0, u32 1, u8 0, f32 length (1.0 in every shipped file: key times are 0..1)
    u16 n + name (n bytes, then a 0)
    u16 a, u16 b, u16 njoints, u16 0xdddd, u32 0      (a/b unknown, kept)
    njoints x joint:
        u32 n + name (n bytes including its 0) = the vkTransform it drives
        u16 index
        u32 nrot,   nrot   x (f32 t, qx, qy, qz, qw)
        u32 npos,   npos   x (f32 t, x, y, z)
        u32 nscale, nscale x (f32 t, x, y, z)
A joint's keys REPLACE the node's local matrix (rotation, then scale, then
translation), so the model's own matrix for that node is the rest pose.
"""
import struct

from . import vkstream


class Anim:
    def __init__(self):
        self.name = ''
        self.path = ''
        self.length = 1.0
        self.head = b''
        self.extra = (0, 0)
        self.joints = []       # [{'name', 'index', 'rot': [[t,x,y,z,w]], 'pos': [[t,x,y,z]], 'scale': [...]}]


def parse(body, data_off):
    b = body
    o = data_off
    a = Anim()
    a.head = b[o:o + 10]
    a.length = struct.unpack_from('<f', b, o + 6)[0]
    o += 10
    n = struct.unpack_from('<H', b, o)[0]
    a.name = b[o + 2:o + 2 + n].decode('latin1')
    o += 2 + n + 1
    ea, eb, nj, _dd, _z = struct.unpack_from('<HHHHI', b, o)
    a.extra = (ea, eb)
    o += 12
    for _ in range(nj):
        n = struct.unpack_from('<I', b, o)[0]
        name = b[o + 4:o + 4 + n - 1].decode('latin1')
        o += 4 + n
        idx = struct.unpack_from('<H', b, o)[0]
        o += 2
        j = {'name': name, 'index': idx}
        for key, w in (('rot', 5), ('pos', 4), ('scale', 4)):
            k = struct.unpack_from('<I', b, o)[0]
            o += 4
            vals = struct.unpack_from(f'<{k * w}f', b, o)
            o += 4 * k * w
            j[key] = [list(vals[i * w:(i + 1) * w]) for i in range(k)]
        a.joints.append(j)
    a.end = o
    return a


def anims_in(d):
    """[(path, Anim)] for every vkJointAnimation in an archive."""
    out = []
    pieces, _ = vkstream.split(d)
    for p in pieces:
        if p.cls == 'vkJointAnimation':
            a = parse(p.body, p.data_off)
            a.path = p.path or ''
            out.append(a)
    return out


def short(path):
    return path.replace(chr(92), '/').split('/')[-1]
