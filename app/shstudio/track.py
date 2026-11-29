"""Spy Hunter .AI track graph: ShTrackNode -> lineSplineNode point lists."""
import re, struct


def splines(d):
    """Return list of (name, [(x,y,z,dx,dy,dz,w), ...])."""
    out = []
    for m in re.finditer(rb'lineSplineNode[0-9a-zA-Z_]*\x00', d):
        p = m.end()
        if p + 6 > len(d):
            continue
        n = struct.unpack_from('<H', d, p + 4)[0]
        if not 1 < n < 5000 or p + 6 + n * 28 > len(d):
            continue
        pts = [struct.unpack_from('<7f', d, p + 6 + i * 28) for i in range(n)]
        if all(abs(v) < 1e6 for pt in pts for v in pt[:3]):
            out.append((m.group()[:-1].decode(), pts))
    return out
