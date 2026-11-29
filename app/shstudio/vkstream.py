"""Splitting and re-assembling vk object streams (.PCK), so objects can be
replaced, inserted (e.g. a texture copied from another level) or resized.

Each top-level object ends with the length-prefixed source path of the NEXT
object (the stream header holds the first one's). An object's "own" path is
therefore the trailer of the object before it. A Piece keeps an object's body
(everything except its trailer) plus its own path; joining re-creates the
trailers from the next piece's path.
"""
import struct

from . import vk


class Piece:
    __slots__ = ('cls', 'name', 'body', 'path', 'data_off')

    def __repr__(self):
        return f'<{self.cls or "header"} {self.name!r} {len(self.body)}B path={self.path!r}>'


def _split_trailer(seg):
    """seg = object bytes incl. trailer -> (body, trailer_path or None)."""
    for back in range(5, 300):
        t = len(seg) - back
        if t < 0:
            break
        n = struct.unpack_from('<I', seg, t)[0]
        if n == back - 4 and seg[-1:] == b'\0' and n > 1:
            s = seg[t + 4:-1]
            if all(32 <= c < 127 for c in s):
                return seg[:t], s.decode('latin1')
    return seg, None


def split(d):
    obs = list(vk.objects(d))
    pieces = []
    paths = []
    for ob in obs:
        seg = d[ob.start:ob.end]
        body, nxt = _split_trailer(seg)
        p = Piece()
        p.cls, p.name, p.body, p.data_off = ob.cls, ob.name, body, (ob.data_off - ob.start) if ob.data_off else None
        pieces.append(p)
        paths.append(nxt)
    # the header (kind 1) body is magic+ver+kind; its "trailer" is the first object's path
    for i, p in enumerate(pieces):
        p.path = paths[i - 1] if i > 0 else None
    pieces[-1].path = pieces[-1].path
    tail_path = paths[-1]
    return pieces, tail_path


def _trailer(path):
    b = path.encode('latin1') + b'\0'
    return struct.pack('<I', len(b)) + b


def join(pieces, tail_path):
    out = []
    for i, p in enumerate(pieces):
        out.append(p.body)
        nxt = pieces[i + 1].path if i + 1 < len(pieces) else tail_path
        if nxt is not None:
            out.append(_trailer(nxt))
    return b''.join(out)


def texture_names(pieces):
    return {p.name.replace('\\', '/').split('/')[-1].lower(): i for i, p in enumerate(pieces)
            if p.cls == 'vkDMATexture'}


def copy_texture(dst_pieces, src_d, name):
    """Copy the vkDMATexture called `name` (basename) from archive bytes src_d into
    dst_pieces (inserted after the last texture). Returns True if added."""
    key = name.replace('\\', '/').split('/')[-1].lower()
    if key in texture_names(dst_pieces):
        return False
    src_pieces, _ = split(src_d)
    for p in src_pieces:
        if p.cls == 'vkDMATexture' and p.name.replace('\\', '/').split('/')[-1].lower() == key:
            last = max(i for i, q in enumerate(dst_pieces) if q.cls == 'vkDMATexture')
            q = Piece()
            q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path or p.name, p.data_off
            dst_pieces.insert(last + 1, q)
            return True
    raise KeyError(f'texture {name} not found in the source archive')
