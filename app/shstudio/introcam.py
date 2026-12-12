"""The pre-mission camera (the flyover before a level starts), from the end of the .AI file.

Read by ShLevel::initSplines (0x1537b8) after the road graph and the spline bank (u16 count,
lines): two blocks, EYE (where the camera is) then LOOK (what it looks at), each
    u16 n (<= 30), f32 start frame (unused), f32 end frame (/30 = the flyover's length),
    n x (f32 seconds, f32 distance along the block's line), then that line:
    vkLineSpline = u16 name length + name (NUL), f32 length, u16 count, count x (xyz, unit
    direction xyz, w = distance to the next point; the last point's w gives the line's end).
updateLevelStart (0x1581e8) moves each point along its line: distance = the keys' distance
interpolated in time (the first key's distance ignored: it starts at 0; the line's end once
the last key's time is past), position = P_i + dir_i * (distance into segment i). ShCamera
update(eye, look) turns the camera at the look point (roll 0, FOV untouched). The length is
max(end frame of the two)/30; the last 2 % blends into the chase camera, then X starts.

The game's own flyovers are shots joined by cuts: a key, then one 0.000166 s later a key far
along the line (the camera jumps). The objective captions are tied to the EYE key segments
(ShStartLevelState::draw: segments 1, 3, 5 ... = shots 1, 2, 3 ... when every shot is followed
by a cut, as written here).

Here a flyover is a list of shots: {duration (s), eye: [xyz, ...], look: [xyz, ...]} - the
camera moves along `eye` and its aim along `look`, each at an even speed over the shot."""
import math
import struct

import numpy as np

from . import aifile

MAX_KEYS = 30                 # the game's key arrays (more overwrite the next array and crash)
MAX_SHOTS = MAX_KEYS // 2     # a key ending each shot + a cut key starting the next + the first key
T0 = 1.0 / 30                 # the first key's time in every shipped flyover
CUT = 0.0002                  # a cut: the next key this much later (equal times would divide by zero)
MIN_SHOT = 0.1


class _R:
    def __init__(self, d, p):
        self.d, self.p = d, p

    def u16(self):
        v = struct.unpack_from('<H', self.d, self.p)[0]
        self.p += 2
        return v

    def f(self, n):
        v = struct.unpack_from(f'<{n}f', self.d, self.p)
        self.p += 4 * n
        return v

    def line(self):
        nl = self.u16()
        name = self.d[self.p:self.p + nl].rstrip(b'\0').decode('latin1')
        self.p += nl
        length = self.f(1)[0]
        n = self.u16()
        pts = np.array([self.f(7) for _ in range(n)], np.float64).reshape(-1, 7)
        return {'name': name, 'length': length, 'pts': pts}

    def block(self):
        o = self.p
        n = self.u16()
        t0, t1 = self.f(2)
        keys = np.array([self.f(2) for _ in range(n)], np.float64).reshape(-1, 2)
        return {'off': o, 'start': t0, 'end': t1, 'keys': keys, 'line': self.line()}


def read_blocks(d):
    """-> (eye block, look block, end offset) or None (no flyover in this file)."""
    ai = aifile.parse(d)
    if ai.get('version', 0) < 7:
        return None
    r = _R(d, ai['bank_offset'])
    for _ in range(r.u16()):
        r.line()
    eye = r.block()
    look = r.block()
    return eye, look, r.p


# ------------------------------------------------------------------ the game's motion
def _cum(line):
    w = line['pts'][:, 6] if len(line['pts']) else np.zeros(0)
    return np.concatenate([[0.0], np.cumsum(w)])


def line_pos(line, s):
    """Where the game puts a point `s` along the line."""
    P = line['pts']
    if not len(P):
        return np.zeros(3)
    c = _cum(line)
    i = int(np.clip(np.searchsorted(c, s, side='right') - 1, 0, len(P) - 1))
    return P[i, :3] + P[i, 3:6] * min(max(s - c[i], 0.0), P[i, 6])


def line_end(line):
    P = line['pts']
    return P[-1, :3] + P[-1, 3:6] * P[-1, 6]


def dist_at(block, t):
    """The block's distance along its line at time t (as updateLevelStart works it out)."""
    K = block['keys']
    if len(K) < 2:
        return 0.0
    if t >= K[-1, 0]:
        return float(_cum(block['line'])[-1])
    D = K[:, 1] - K[0, 1]
    return float(np.interp(t, K[:, 0], D))


def _piece(line, a, b):
    """The line's polyline from distance a to b."""
    c = _cum(line)
    P = line['pts']
    out = [line_pos(line, a)]
    for i in range(1, len(c)):
        if a < c[i] < b:
            out.append(P[i, :3] if i < len(P) else line_end(line))
    out.append(line_pos(line, b))
    return out


# ------------------------------------------------------------------ shots
def shots_of(eye, look):
    """The flyover as shots: runs of time between cuts (key pairs less than 0.01 s apart)."""
    ts = []
    for t in sorted(np.concatenate([eye['keys'][:, 0], look['keys'][:, 0]]).tolist()):
        if not ts or t - ts[-1] > 1e-6:       # the same key in both blocks (not rounded: a cut is 0.0002 s)
            ts.append(t)
    if not ts:
        return []
    spans, start = [], ts[0]
    for a, b in zip(ts, ts[1:]):
        if b - a < 0.01:                      # a cut
            if a - start > 1e-3:
                spans.append((start, a))
            start = b
    end = max(eye['end'], look['end']) / 30.0
    last = max(ts[-1], end)
    if last - start > 1e-3:
        spans.append((start, last))
    shots = []
    for ta, tb in spans:
        e = _piece(eye['line'], dist_at(eye, ta), dist_at(eye, tb))
        k = _piece(look['line'], dist_at(look, ta), dist_at(look, tb))
        shots.append({'duration': round(tb - ta, 4),
                      'eye': [[round(float(v), 3) for v in p] for p in e],
                      'look': [[round(float(v), 3) for v in p] for p in k]})
    return shots


def read(d):
    """{'shots': [...], 'length': seconds, 'eye_line', 'look_line'} or None."""
    r = read_blocks(d)
    if not r:
        return None
    eye, look, _ = r
    return {'shots': shots_of(eye, look), 'length': round(max(eye['end'], look['end']) / 30.0, 3),
            'eye_line': eye['line']['name'], 'look_line': look['line']['name']}


def _clean(pts):
    out = []
    for p in pts:
        p = [float(v) for v in p][:3]
        if len(p) != 3 or not all(math.isfinite(v) for v in p):
            raise ValueError('a camera point is not a number')
        if not out or math.dist(out[-1], p) > 1e-3:
            out.append(p)
    return out


def _line_bytes(name, Q):
    """A vkLineSpline through the points Q (at least 2, no two the same in a row)."""
    Q = np.asarray(Q, np.float64)
    seg = Q[1:] - Q[:-1]
    w = np.linalg.norm(seg, axis=1)
    dirs = seg / w[:, None]
    nm = name.encode('latin1') + b'\0'
    out = [struct.pack('<H', len(nm)), nm, struct.pack('<fH', float(w.sum()), len(w))]
    for i in range(len(w)):
        out.append(struct.pack('<7f', *Q[i], *dirs[i], w[i]))
    return b''.join(out)


def _block(shots, key, name):
    """One block: the line through every shot's points (cuts are its jumps) and its keys."""
    Q, starts, ends = [], [], []
    for sh in shots:
        pts = _clean(sh[key])
        if not pts:
            raise ValueError('every shot needs a camera and a look-at point')
        if Q and math.dist(Q[-1], pts[0]) <= 1e-3:
            pts = pts[1:] or [Q[-1]]
            first = len(Q) - 1
        else:
            first = len(Q)
        Q += [p for p in pts if not Q or math.dist(Q[-1], p) > 1e-3]
        starts.append(first)
        ends.append(len(Q) - 1)
    if len(Q) < 2:                            # a camera that never moves still needs a line
        Q.append([Q[0][0], Q[0][1], Q[0][2] + 0.01])
    Qa = np.asarray(Q, np.float64)
    cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(Qa[1:] - Qa[:-1], axis=1))])
    keys, t = [(T0, 0.0)], T0
    for j, sh in enumerate(shots):
        if j:
            t += CUT
            keys.append((t, cum[starts[j]]))
        t += float(sh['duration'])
        keys.append((t, cum[ends[j]]))
    keys[-1] = (keys[-1][0], cum[-1])         # the last key ends the line (else the camera snaps)
    head = struct.pack('<Hff', len(keys), T0 * 30, t * 30) + b''.join(struct.pack('<2f', a, b) for a, b in keys)
    return head + _line_bytes(name, Qa)


def check(shots):
    if not shots:
        raise ValueError('The flyover needs at least one shot')
    if len(shots) > MAX_SHOTS:
        raise ValueError(f'At most {MAX_SHOTS} shots (the game keeps {MAX_KEYS} camera keys)')
    for i, sh in enumerate(shots):
        if not (MIN_SHOT <= float(sh.get('duration') or 0) <= 600):
            raise ValueError(f'Shot {i + 1}: the time must be {MIN_SHOT} to 600 seconds')
        e, k = _clean(sh.get('eye') or []), _clean(sh.get('look') or [])
        if not e or not k:
            raise ValueError(f'Shot {i + 1} needs a camera and a look-at point')
        if math.dist(e[0], k[0]) < 0.05 or math.dist(e[-1], k[-1]) < 0.05:
            raise ValueError(f'Shot {i + 1}: the camera sits on the point it looks at')


def write(d, shots):
    """The .AI file with its flyover replaced by these shots."""
    check(shots)
    r = read_blocks(d)
    if not r:
        raise ValueError('This level has no pre-mission camera to change')
    eye, look, end = r
    return (bytes(d[:eye['off']]) + _block(shots, 'eye', eye['line']['name'] or 'lineSplineNodeEye')
            + _block(shots, 'look', look['line']['name'] or 'lineSplineNodeLook') + bytes(d[end:]))
