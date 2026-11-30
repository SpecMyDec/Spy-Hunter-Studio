"""Full read/write of vkTrack class data (a level's world geometry).

    header      0x16 bytes (kept), u32 nnodes
    top tree    nnodes x 40 B: u32 axis, f32 a, f32 b, u16 c0, u16 c1, f32 bbox[6]
    materials   u32 n, n x (u16 ntex, ntex x (u16 len, name, 0, u16 tag), 8 flag bytes)
    u32 ngroups
    group       u16 nverts, u16 nmesh, nmesh x mesh, u16 0, u32 ncnodes, ncnodes x 16 B
                (u32 axis, f32 a, f32 b, u16 c0, u16 c1)
    mesh        u16 mat, u32 nverts, u32 nstrips, u16 lens[nstrips], nverts x 24 B
    tail        8 zero bytes

Trees (both levels): child0 holds the high side and child1 the low side of the
split axis; a = min(child0 bounds on axis) - 0.01, b = max(child1 bounds on axis)
+ 0.01. Node ids are pre-order (child0 = next id). A child id with bit 15 set
is a leaf: in the top tree the group index, in a group tree the group-local
index of the triangle's first vertex (every strip triangle is one leaf, so the
visible triangles are the collision). The top tree root box is padded by 2.

A mesh can be left out of collision by not giving its triangles leaves
(Mesh.collide = False), or single triangles (Mesh.skip). The game reads collision only
through these trees (but a group with no leaf at all crashes it).
"""
import struct

import numpy as np

VDT = np.dtype([('p', '<f4', 3), ('c', 'u1', 4), ('uv', '<f4', 2)])
EPS = 0.01


class Mesh:
    def __init__(self, mat, lens, verts, collide=True, skip=None):
        self.mat = mat
        self.lens = list(lens)
        self.v = verts            # structured array VDT (copy, writable)
        self.collide = collide
        # strip triangles (by the mesh-local index of their first vertex) left out of the
        # collision tree although the mesh collides
        self.skip = set(skip or ())

    @property
    def ntri(self):
        return sum(l - 2 for l in self.lens)

    def copy(self):
        return Mesh(self.mat, self.lens, self.v.copy(), self.collide, self.skip)


class Group:
    def __init__(self):
        self.meshes = []
        self.ctree = None         # raw original collision block bytes (kept until dirty)
        self.dirty = False

    @property
    def nverts(self):
        return sum(len(m.v) for m in self.meshes)

    def bbox(self):
        P = np.concatenate([m.v['p'] for m in self.meshes]) if self.meshes else np.zeros((1, 3), np.float32)
        return P.min(0), P.max(0)


class Track:
    """header: bytes; materials: list of raw entry bytes + parsed info; groups: [Group]."""

    # ------------------------------------------------------------ parse
    @classmethod
    def parse(cls, b):
        t = cls()
        t.header = b[:0x16]
        nn = struct.unpack_from('<I', b, 0x16)[0]
        o = 0x1a
        t.top_raw = b[o:o + nn * 40]
        t.top_nodes = [struct.unpack_from('<IffHH6f', b, o + k * 40) for k in range(nn)]
        o += nn * 40
        nmat = struct.unpack_from('<I', b, o)[0]
        o += 4
        t.mat_raw, t.mat_info = [], []
        for _ in range(nmat):
            s = o
            nt = struct.unpack_from('<H', b, o)[0]
            o += 2
            texs = []
            for _ in range(nt):
                ln = struct.unpack_from('<H', b, o)[0]
                texs.append(b[o + 2:o + 2 + ln].decode('latin1'))
                o += 2 + ln + 1 + 2
            o += 8
            t.mat_raw.append(b[s:o])
            t.mat_info.append({'textures': texs, 'flags': b[o - 8:o].hex()})
        ng = struct.unpack_from('<I', b, o)[0]
        o += 4
        t.groups = []
        for _ in range(ng):
            g = Group()
            nv, nm = struct.unpack_from('<HH', b, o)
            o += 4
            for _ in range(nm):
                mat, mnv, ns = struct.unpack_from('<HII', b, o)
                lens = struct.unpack_from(f'<{ns}H', b, o + 10)
                o += 10 + 2 * ns
                v = np.frombuffer(b, dtype=VDT, count=mnv, offset=o).copy()
                o += mnv * 24
                g.meshes.append(Mesh(mat, lens, v))
            z, nc = struct.unpack_from('<HI', b, o)
            g.ctree = b[o:o + 6 + nc * 16]
            o += 6 + nc * 16
            # which meshes have collision leaves
            leaves = set()
            for k in range(nc):
                c0, c1 = struct.unpack_from('<HH', b, o - nc * 16 + k * 16 + 12)
                for c in (c0, c1):
                    if c & 0x8000:
                        leaves.add(c & 0x7fff)
            base = 0
            for m in g.meshes:
                starts, k = [], 0
                for ln in m.lens:
                    starts += [k + i for i in range(ln - 2)]
                    k += ln
                inside = [t for t in starts if base + t in leaves]
                m.collide = bool(inside)
                m.skip = set(starts) - set(inside) if inside else set()
                base += len(m.v)
            t.groups.append(g)
        t.tail = b[o:]
        t.top_dirty = False
        return t

    # ------------------------------------------------------------ geometry access
    def all_meshes(self):
        for gi, g in enumerate(self.groups):
            for mi, m in enumerate(g.meshes):
                yield gi, mi, m

    def mark(self, gi):
        self.groups[gi].dirty = True
        self.top_dirty = True

    # ------------------------------------------------------------ trees
    @staticmethod
    def _build(items, boxes, leaf_of):
        """Pre-order kd tree over items (indices into boxes = (lo[N,3], hi[N,3])).
        Returns list of nodes (axis, a, b, c0, c1) and the root child id."""
        lo_all, hi_all = boxes
        nodes = []

        def rec(ids):
            if len(ids) == 1:
                return 0x8000 | leaf_of(ids[0])
            lo = lo_all[ids].min(0)
            hi = hi_all[ids].max(0)
            best = None
            for ax_try in range(3):
                ext = hi[ax_try] - lo[ax_try]
                if ext <= 0 and best is not None:
                    continue
                cen = (lo_all[ids, ax_try] + hi_all[ids, ax_try]) * 0.5
                order = ids[np.argsort(cen, kind='stable')]
                n = len(order)
                # candidate split points around the median; score = overlap of the halves vs extent
                for half in sorted({n // 2, max(1, n // 3), min(n - 1, 2 * n // 3)}):
                    lw, hg = order[:half], order[half:]
                    ov = max(0.0, float(hi_all[lw, ax_try].max() - lo_all[hg, ax_try].min()))
                    bal = abs(half - n / 2) / n
                    score = ov / max(ext, 1e-6) + 0.3 * bal
                    if best is None or score < best[0]:
                        best = (score, ax_try, lw, hg)
            _, ax, low, high = best
            me = len(nodes)
            nodes.append(None)
            c0 = rec(high)
            c1 = rec(low)
            a = float(lo_all[high, ax].min()) - EPS
            b = float(hi_all[low, ax].max()) + EPS
            nodes[me] = (ax, a, b, c0, c1)
            return me
        root = rec(np.asarray(items))
        return nodes, root

    def group_ctree(self, g):
        tris_lo, tris_hi, leaf = [], [], []
        base = 0
        for m in g.meshes:
            P = m.v['p']
            if m.collide:
                k = 0
                for ln in m.lens:
                    for i in range(ln - 2):
                        if k + i in m.skip:
                            continue
                        t = P[k + i:k + i + 3]
                        tris_lo.append(t.min(0))
                        tris_hi.append(t.max(0))
                        leaf.append(base + k + i)
                    k += ln
            base += len(m.v)
        if base >= 0x8000:
            raise ValueError(f'a group can hold at most 32767 vertices (this one has {base})')
        if len(leaf) < 2:
            if len(leaf) == 1:      # duplicate the single triangle so the root is a node
                tris_lo.append(tris_lo[0]); tris_hi.append(tris_hi[0]); leaf.append(leaf[0])
            else:
                return struct.pack('<HI', 0, 0)
        boxes = (np.array(tris_lo, np.float32), np.array(tris_hi, np.float32))
        nodes, root = self._build(np.arange(len(leaf)), boxes, lambda i: leaf[i])
        out = [struct.pack('<HI', 0, len(nodes))]
        out += [struct.pack('<IffHH', *n) for n in nodes]
        return b''.join(out)

    def top_tree(self):
        lo = np.zeros((len(self.groups), 3), np.float32)
        hi = np.zeros((len(self.groups), 3), np.float32)
        for i, g in enumerate(self.groups):
            lo[i], hi[i] = g.bbox()
        nodes, root = self._build(np.arange(len(self.groups)), (lo, hi), lambda i: i)
        # node boxes = union of children; root padded by 2
        def box(c):
            if c & 0x8000:
                return lo[c & 0x7fff], hi[c & 0x7fff]
            return boxes[c]
        boxes = [None] * len(nodes)
        for k in range(len(nodes) - 1, -1, -1):     # children have larger ids (pre-order)
            ax, a, b, c0, c1 = nodes[k]
            l0, h0 = box(c0)
            l1, h1 = box(c1)
            boxes[k] = (np.minimum(l0, l1), np.maximum(h0, h1))
        out = []
        for k, (ax, a, b, c0, c1) in enumerate(nodes):
            l, h = boxes[k]
            if k == 0:
                l, h = l - 2, h + 2
            out.append(struct.pack('<IffHH6f', ax, a, b, c0, c1, *l.tolist(), *h.tolist()))
        return nodes, b''.join(out)

    # ------------------------------------------------------------ write
    def serialize(self):
        out = [self.header]
        if self.top_dirty:
            nodes, raw = self.top_tree()
            out += [struct.pack('<I', len(nodes)), raw]
        else:
            out += [struct.pack('<I', len(self.top_raw) // 40), self.top_raw]
        out.append(struct.pack('<I', len(self.mat_raw)))
        out += self.mat_raw
        out.append(struct.pack('<I', len(self.groups)))
        for g in self.groups:
            out.append(struct.pack('<HH', g.nverts, len(g.meshes)))
            for m in g.meshes:
                out.append(struct.pack('<HII', m.mat, len(m.v), len(m.lens)))
                out.append(struct.pack(f'<{len(m.lens)}H', *m.lens))
                out.append(np.ascontiguousarray(m.v, dtype=VDT).tobytes())
            out.append(self.group_ctree(g) if (g.dirty or g.ctree is None) else g.ctree)
        out.append(self.tail)
        return b''.join(out)

    # ------------------------------------------------------------ materials
    def add_material(self, raw, info):
        """Append a material entry (raw bytes as read from another track); returns its index."""
        for i, r in enumerate(self.mat_raw):
            if r == raw:
                return i
        self.mat_raw.append(raw)
        self.mat_info.append(info)
        return len(self.mat_raw) - 1

    @staticmethod
    def make_material(texture_name, flags=b'\x00' * 8, tag=0xffff):
        n = texture_name.encode('latin1')
        raw = struct.pack('<HH', 1, len(n)) + n + b'\0' + struct.pack('<H', tag) + flags
        return raw, {'textures': [texture_name], 'flags': flags.hex()}
