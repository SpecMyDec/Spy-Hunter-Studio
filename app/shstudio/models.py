"""vkModel scene graphs (vehicles, props, *_ext prop placements) in XXD.PCK.

Each node: u32 id (not for the root), u32 len, class name, 0, u8 ver, 00 00 03,
class header, u32 child count + children (each with its id, numbered
pre-order), then the node's own data AFTER its children (post-order):
  vkTransform    ... 4x4 matrix (rows, translation in the last row)
  vkPS2TriStrips ... u32 nverts, u32 ?, nverts x 24 B (f32 xyz, s8 normal[4],
                     f32 uv), u32 nstrips, u16 lens[], then PS2 GPU packets
  vkModelRef     u32 len, model name, u32 flags, 4x4 matrix (an instance)
  vkRangeSwitch  children are levels of detail (the biggest is used here)
This reader is for display: it pulls those pieces out by structure + search.
"""
import re
import struct

import numpy as np

from . import vk

HDR = re.compile(rb'(vk[A-Z][A-Za-z0-9]+)\x00.\x00\x00\x03', re.S)
PARENTS = {'vkModel', 'vkAnimationNode', 'vkGroup', 'vkTransform', 'vkRangeSwitch', 'vkGeom', 'vkPS2TriStrips',
           'vkPS2Shader', 'vkPS2MPShader', 'vkSwitch', 'vkLOD'}
VTX = np.dtype([('p', '<f4', 3), ('n', 'i1', 4), ('uv', '<f4', 2)])


def _is_matrix(f):
    if not (abs(f[3]) < 1e-4 and abs(f[7]) < 1e-4 and abs(f[11]) < 1e-4 and abs(f[15] - 1) < 1e-4):
        return False
    R = np.array(f).reshape(4, 4)[:3, :3]
    s = np.linalg.norm(R, axis=1)
    return bool(np.all(s > 1e-3) and np.all(s < 1e3) and np.all(np.abs(f[12:15]) < 1e6))


class Node:
    __slots__ = ('cls', 'off', 'end', 'name', 'kids', 'id', 'ref')

    def __init__(self, cls, off):
        self.cls, self.off, self.kids, self.name, self.end, self.id = cls, off, [], '', off, 0


def parse_tree(seg):
    """seg = one top-level vkModel object's bytes. Returns root Node, headers list."""
    hdrs = [(m.start(), m.group(1).decode()) for m in HDR.finditer(seg)]
    hdrs = [h for h in hdrs if h[1] != 'vkPlugIns']
    if not hdrs or hdrs[0][1] != 'vkModel':
        return None, hdrs
    def u32(o):
        return struct.unpack_from('<I', seg, o)[0] if 0 <= o <= len(seg) - 4 else -1

    def name_at(off, cls):
        base = off + len(cls) + 1 + 4
        if cls == 'vkDMATexture' and u32(base) == 0:
            return ''               # an unnamed texture holding a texture sequence (the IES choppers' gates)
        for o in range(base, base + 32):
            ln = u32(o)
            if 2 < ln < 200 and seg[o + 4 + ln - 1:o + 4 + ln] == b'\0':
                s = seg[o + 4:o + 4 + ln - 1]
                if all(32 <= c < 127 for c in s) and len(s) > 1:
                    return s.decode('latin1')
        return ''

    nodes = []
    for k, (off, cls) in enumerate(hdrs):
        n = Node(cls, off)
        n.id = u32(off - 8) if k else 1
        if cls in ('vkModel', 'vkTransform', 'vkDMATexture', 'vkModelRef', 'vkTextureSequence'):
            n.name = name_at(off, cls)
        n.ref = None
        if cls == 'vkPS2TriStrips':
            n.ref = u32(off + len(cls) + 1 + 22)
        elif cls == 'vkPS2Shader':          # u8 child count, then the texture's id
            n.ref = u32(off + len(cls) + 1 + 19)
        elif cls == 'vkPS2MPShader':        # multi-pass: u32 pass count, then the first pass's shader id
            n.ref = u32(off + len(cls) + 1 + 22)
        nodes.append(n)
    byid = {n.id: n for n in nodes}
    # nesting: children follow their parent's header in pre-order (ids count up).
    # Child counts: named nodes (transform/group/switch) carry an exact count in their
    # header; geometry, strips and multi-pass shaders a u32 just before the first child;
    # plain shaders a u8. Children may also be back-references to earlier ids (shared
    # shaders/geometry) that take a slot without a header, so a parent can still have
    # slots left when the next real node is not its child: what a class may contain
    # decides that (strips hold shaders, shaders hold shaders/textures, textures nothing).
    SHADERS = ('vkPS2Shader', 'vkPS2MPShader')
    TEXTURES = ('vkDMATexture', 'vkFBTexture', 'vkTextureSequence')

    def allowed(parent, child):
        pc, cc = parent.cls, child.cls
        # a shader's texture may be an unnamed vkDMATexture holding a vkTextureSequence,
        # which holds its frames (IES_chopper_gate.vk / IES_chopper_turbo.vk)
        if pc == 'vkDMATexture':
            return cc == 'vkTextureSequence'
        if pc == 'vkTextureSequence':
            return cc == 'vkDMATexture'
        if pc in TEXTURES:
            return False
        if pc in SHADERS:
            return cc in SHADERS or cc in TEXTURES
        if pc == 'vkPS2TriStrips':
            return cc in SHADERS
        if pc == 'vkGeom':
            return cc == 'vkPS2TriStrips' or cc in SHADERS
        return cc not in SHADERS and cc not in TEXTURES

    def header_count(n):
        o = n.off + len(n.cls) + 1 + 8
        ln = u32(o)
        if not 0 <= ln < 256:
            return None
        c = u32(o + 4 + ln + 10)
        return c if 0 <= c <= 4096 else None

    stack = []
    root = nodes[0]
    for k, n in enumerate(nodes):
        if k:
            while stack and (stack[-1][1] <= 0 or not allowed(stack[-1][0], n)):
                stack.pop()
            if stack:
                stack[-1][0].kids.append(n)
                stack[-1][1] -= 1
        cnt = 0
        nx = nodes[k + 1] if k + 1 < len(nodes) else None
        if n.cls in ('vkTransform', 'vkGroup', 'vkRangeSwitch', 'vkSwitch', 'vkLOD'):
            cnt = header_count(n) or 0
        elif nx is not None and nx.id == n.id + 1 and nx.off - n.off < 400:
            if n.cls == 'vkPS2Shader':
                cnt = seg[nx.off - 9]
            elif n.cls == 'vkDMATexture' and nx.cls == 'vkTextureSequence':
                cnt = seg[nx.off - 9]           # u8, like a shader's
            elif n.cls == 'vkTextureSequence' and nx.cls == 'vkDMATexture':
                cnt = u32(nx.off - 12)          # its frames
            elif n.cls in PARENTS:
                cnt = u32(nx.off - 12)
        if n.cls == 'vkModel' and k == 0 and cnt <= 0:
            cnt = 1
        if 0 < cnt <= 4096:
            stack.append([n, cnt])
    parse_tree.byid = byid
    # subtree end = start (id field) of the next header after the subtree
    order = []

    def walk(n):
        order.append(n)
        for c in n.kids:
            walk(c)
    walk(root)
    starts = {h[0]: i for i, h in enumerate(hdrs)}

    def last_desc(n):
        return last_desc(n.kids[-1]) if n.kids else n
    for n in order:
        ld = last_desc(n)
        i = starts[ld.off]
        n.end = hdrs[i + 1][0] - 8 if i + 1 < len(hdrs) else len(seg)
    return root, hdrs


def _strips(seg, start, stop):
    """Find nverts/verts/strip lengths in seg[start:stop]."""
    for o in range(start, min(stop, len(seg)) - 8):
        nv = struct.unpack_from('<I', seg, o)[0]
        if not 3 <= nv <= 20000:
            continue
        vo = o + 8
        so = vo + nv * 24
        if so + 4 > len(seg):
            continue
        ns = struct.unpack_from('<I', seg, so)[0]
        if not 1 <= ns <= nv or so + 4 + 2 * ns > len(seg):
            continue
        lens = struct.unpack_from(f'<{ns}H', seg, so + 4)
        if sum(lens) != nv or min(lens) < 3:
            continue
        v = np.frombuffer(seg, VTX, nv, vo)
        if not np.all(np.isfinite(v['p'])) or np.abs(v['p']).max() > 1e5:
            continue
        return v.copy(), list(lens)
    return None, None


def _last_matrix(seg, lo, hi):
    for o in range(hi - 64, lo - 1, -1):
        f = struct.unpack_from('<16f', seg, o)
        if _is_matrix(f):
            return np.array(f, np.float64).reshape(4, 4), o
    return None, None


_SHADER_TEX = re.compile(rb'vkDMATexture\x00([\x00-\xff])\x00\x00\x03([\x00-\xff]{4})')


def uv_scroll(seg):
    """Texture scrolls in a model's shaders (waterfalls, fountains, wheel blur): vkPS2Shader
    data follows its vkDMATexture child's name (e). From entry version 0x4f a 10th settings
    byte; past 0x3a, a byte 'texture matrix' at e+37/38, then u32 type, 16 f32 (the start
    matrix) and 3 f32 rates: U and V per second and turns per second (degrees). The game
    (vkPS2Shader::update, every frame) sets the matrix to (rateU t, rateV t) wrapped to
    -1..1, turned by rateR t. -> {texture file name lower case: (u, v, r)}"""
    out = {}
    for m in _SHADER_TEX.finditer(seg):
        ver = m.group(1)[0]
        n = struct.unpack('<I', m.group(2))[0]
        e = m.end() + n
        if ver <= 0x3a or n > 200 or e + 120 > len(seg):
            continue
        o = e + (38 if ver >= 0x4f else 37)
        if seg[o] != 1:
            continue
        r = struct.unpack_from('<3f', seg, o + 69)
        if any(r) and all(abs(x) < 1e4 for x in r):
            name = seg[m.end():e].rstrip(b'\0').decode('latin1').replace(chr(92), '/').split('/')[-1].lower()
            out[name] = tuple(round(float(x), 4) for x in r)
    return out


def read_model(d, ob):
    """-> {'name', 'parts': [{'v','lens','tex','m'}], 'refs': [{'name','m','flags'}], 'textures': {name: (off,end)}}"""
    seg = d[ob.start:ob.end]
    root, hdrs = parse_tree(seg)
    if root is None:
        return None
    out = {'name': root.name, 'parts': [], 'refs': [], 'tex_nodes': {},
           'nodes': []}     # vkTransform hierarchy: {'name', 'parent' (index or -1), 'local' 4x4}

    byid = parse_tree.byid
    # the model's own matrix closes the object (followed by ~18 bytes); keep
    # transform searches in front of it
    _, root_mo = _last_matrix(seg, max(0, len(seg) - 400), len(seg))

    def tex_of(n):
        sh = byid.get(n.ref)
        if sh is not None and sh.cls == 'vkPS2MPShader':
            sh = byid.get(sh.ref)           # base pass (later passes: damage overlay, reflection)
        if sh is None:
            return None
        tx = byid.get(sh.ref)
        if tx is not None and tx.cls == 'vkDMATexture' and not tx.name:
            # a texture sequence: drawn with its first frame
            seq = next((k for k in tx.kids if k.cls == 'vkTextureSequence'), None)
            tx = next((k for k in seq.kids if k.cls == 'vkDMATexture'), None) if seq else None
        return tx.name if tx is not None and tx.cls == 'vkDMATexture' and tx.name else None

    def own_matrix(n, anc):
        """A transform's own data comes after its children: u32, 4x4 matrix, 12 zero
        bytes (80 bytes). When a node is its parent's last child their subtrees end at
        the same byte and the blocks are stacked: the child's first, then the parent's
        (groups add nothing). So count the transforms that end at the same place."""
        end = min(n.end, root_mo - 4) if root_mo else n.end
        sharing = [a for a in anc if (min(a.end, root_mo - 4) if root_mo else a.end) == end and a.cls != 'vkModel']
        k = sum(1 for a in sharing if a.cls == 'vkTransform')
        unknown = [a for a in sharing if a.cls not in ('vkTransform', 'vkGroup')]
        base = end - 76 - 80 * k
        for g in (range(0, 400, 4) if unknown else (0,)):
            t = base - g
            if t < n.off:
                break
            f = struct.unpack_from('<16f', seg, t)
            if _is_matrix(f) and seg[t + 64:t + 76] == bytes(12):
                return np.array(f, np.float64).reshape(4, 4)
        m, _ = _last_matrix(seg, n.off, end)      # fallback: the old search
        return m

    def visit(n, M, pi=-1, anc=()):
        if n.cls == 'vkTransform':
            m = own_matrix(n, anc)
            if m is not None:
                M = m @ M
            out['nodes'].append({'name': n.name if n.name != 'vkTransform' else '', 'parent': pi,
                                 'local': (m if m is not None else np.eye(4)).tolist()})
            pi = len(out['nodes']) - 1
        if n.cls == 'vkModelRef':
            name = n.name
            q = seg.find(name.encode('latin1') + b'\0', n.off) + len(name) + 1
            flags = struct.unpack_from('<I', seg, q)[0]
            f = struct.unpack_from('<16f', seg, q + 4)
            out['refs'].append({'name': name, 'flags': flags, 'm': (np.array(f).reshape(4, 4) @ M).tolist(),
                                'local': list(f), 'moff': ob.start + q + 4})
            return
        if n.cls == 'vkPS2TriStrips':
            v, lens = _strips(seg, n.off, n.end)
            if v is not None:
                out['parts'].append({'v': v, 'lens': lens, 'tex': tex_of(n), 'm': M, 'node': pi})
            return
        if n.cls == 'vkDMATexture':
            out['tex_nodes'][n.name] = (n.off, n.end)
        kids = n.kids
        if n.cls == 'vkRangeSwitch' and kids:
            def size(k):
                return (k.end - k.off)
            kids = [max(kids, key=size)]
        for c in kids:
            visit(c, M, pi, anc + (n,))
    visit(root, np.eye(4))
    return out


def models_in(d):
    """All vkModel objects in an archive: {name: Obj}."""
    res = {}
    for ob in vk.objects(d):
        if ob.cls != 'vkModel':
            continue
        seg = d[ob.start:ob.start + 300]
        m = next((x for x in HDR.finditer(seg) if x.group(1) == b'vkModel'), None)
        if not m:
            continue
        o = m.start() + len('vkModel') + 1 + 4 + 4 + 4
        ln = struct.unpack_from('<I', seg, o)[0]
        if 1 < ln < 200:
            res[seg[o + 4:o + 4 + ln - 1].decode('latin1', 'replace')] = ob
    return res


def strip_tris(lens, base=0):
    idx, k = [], base
    for ln in lens:
        for i in range(ln - 2):
            idx += (k + i + 1, k + i, k + i + 2) if i & 1 else (k + i, k + i + 1, k + i + 2)
        k += ln
    return idx
