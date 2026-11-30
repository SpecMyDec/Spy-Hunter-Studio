"""OBJECTS.TXT / MPOBJS.TXT level placement files.

Blocks look like:
    AI 3 {            (or 'Target 0 {', 'Weapon 2 {', 'SatCom 5 {' ...)
      Type Enemy_G6155
      XYZ x y z
      HPR h p r
      Speed s
      Objective 2
      Enabled 1
      TrigXYZ x y z   (may repeat)
    }
Key/value lines are kept verbatim and in order, and the text between blocks
is kept too, so an unchanged file round-trips byte-exact.
"""
import re

HDR = re.compile(r'^\s*(\w+)\s+(-?\d+)\s*\{\s*$')

# multi-word keys used by the game (longest first where one starts another)
MULTI = ('Attack Minimum Distance', 'Attack Proximity', 'Attack Distance', 'Obsolete Distance',
         'Trig Delay', 'Trig Radius')

# The game reads a block's lines in a FIXED ORDER (ShLoadLevel::parse<Kind>): each step
# reads the next line and checks it is the field it expects; optional fields may be
# missing; 'Enabled' is required and an object is dropped when the line in its place is
# something else (an Objective after it, a TrigXYZ before it...); the trigger lines come
# after 'Enabled'. Per kind: the fields before 'Enabled' in order, then those after it.
ORDER = {
    'AI': (['Type', 'XYZ', 'HPR', 'Speed', 'Attack Proximity', 'Attack Distance', 'Attack Minimum Distance',
            'Obsolete Distance', 'Formation', 'Objective'], ['BreakOffTrigXYZ', 'TrigXYZ', 'Trig Delay', 'Trig Radius']),
    'Plane': (['Type', 'XYZ', 'Objective'], ['TrigXYZ', 'Trig Delay', 'Trig Radius']),
    'Target': (['Type', 'XYZ', 'HPR', 'SplineNumber', 'Speed', 'Regen', 'Objective'], ['TrigXYZ']),
    'Waypoint': (['LeftXYZ', 'RightXYZ', 'Objective', 'Height'], []),
    'Reverb': (['LeftXYZ', 'RightXYZ', 'Type', 'Depth'], []),
    'Voice': (['LeftXYZ', 'RightXYZ', 'Type'], []),
    'Animation': (['Model', 'AnimName', 'Duration', 'Direction'], ['TrigXYZ']),
    'Weapon': (['Type', 'XYZ', 'HPR', 'Vel', 'Timeout', 'Objective'], ['TrigXYZ']),
    'Pfx': (['Type', 'XYZ', 'HPR', 'Scale', 'Objective'], ['TrigXYZ']),
    'Sound': (['Type', 'Name', 'Volume', 'Pitch', 'Distance', 'Falloff', 'XYZ', 'EXYZ', 'Direction', 'Angle',
               'AngleFalloff'], ['TrigXYZ']),
    'Splash': (['XYZ', 'Radius', 'Depth', 'Delay'], ['TrigXYZ']),
    'VanDrop': (['XYZ', 'Last'], []),
    'SatCom': (['XYZ', 'HPR', 'Objective'], []),
    'StartPos': (['XYZ', 'HPR'], []),
}
_TRIG_FOLLOW = ('Trig Delay', 'Trig Radius')


def game_order(kind, fields):
    """The block's fields in the order the game reads them (see ORDER). Fields before
    'Enabled' are sorted into place; the trigger lines keep their own order after it, a
    Trig Delay / Trig Radius staying with the TrigXYZ before it. Unknown kinds and
    blocks without 'Enabled' are returned as they are."""
    if kind not in ORDER or not any(f[0] == 'Enabled' for f in fields):
        return [list(f) for f in fields]
    before, after = ORDER[kind]
    rank = {k: i for i, k in enumerate(before)}
    head = sorted([list(f) for f in fields if f[0] in rank], key=lambda f: rank[f[0]])
    en = [list(f) for f in fields if f[0] == 'Enabled'][-1:]
    tail = [list(f) for f in fields if f[0] in after]
    other = [list(f) for f in fields if f[0] not in rank and f[0] not in after and f[0] != 'Enabled']
    # a Trig Delay / Radius belongs to the TrigXYZ before it: one written before any
    # TrigXYZ goes after the first
    out_tail, pending = [], []
    for f in tail:
        if f[0] in _TRIG_FOLLOW and not any(g[0] == 'TrigXYZ' for g in out_tail):
            pending.append(f)
        else:
            out_tail.append(f)
            if f[0] == 'TrigXYZ' and pending:
                out_tail += pending
                pending = []
    out_tail += pending
    return head + other + en + out_tail


class Block:
    def __init__(self, kind, index):
        self.kind, self.index = kind, index
        self.fields = []        # [key, value-string]
        self.pre = '\n'         # text before the block header

    def get(self, key, default=None):
        for k, v in self.fields:
            if k == key:
                return v
        return default

    def set(self, key, value):
        for f in self.fields:
            if f[0] == key:
                f[1] = value
                return
        self.fields.append([key, value])

    def xyz(self, key='XYZ'):
        v = self.get(key)
        try:
            return [float(x) for x in v.split()] if v else None
        except ValueError:
            return None

    def to_dict(self):
        return {'kind': self.kind, 'index': self.index,
                'fields': [list(f) for f in self.fields], 'pre': self.pre}

    @staticmethod
    def from_dict(o):
        b = Block(str(o['kind']), int(o['index']))
        b.fields = [[str(k), str(v)] for k, v in o['fields']]
        b.pre = o.get('pre', '\n')
        return b


class ObjFile:
    def __init__(self, blocks, tail='', newline='\n'):
        self.blocks, self.tail, self.newline = blocks, tail, newline


def split_kv(line):
    s = line.strip()
    for mk in MULTI:
        if s.startswith(mk + ' ') or s == mk:
            return mk, s[len(mk):].strip()
    parts = s.split(None, 1)
    return parts[0], (parts[1] if len(parts) > 1 else '')


def parse(text):
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.split(newline)
    blocks, cur, pending = [], None, []
    for line in lines:
        if cur is None:
            m = HDR.match(line)
            if m:
                cur = Block(m.group(1), int(m.group(2)))
                cur.pre = ''.join(l + newline for l in pending)
                pending = []
            else:
                pending.append(line)
            continue
        if line.strip() == '}':
            blocks.append(cur)
            cur = None
        elif line.strip():
            cur.fields.append(list(split_kv(line)))
    return ObjFile(blocks, newline.join(pending), newline)


def write(of):
    nl = of.newline
    out = []
    for b in of.blocks:
        pre = b.pre.replace('\r\n', '\n').replace('\n', nl)
        s = pre + f'{b.kind} {b.index} {{' + nl
        for k, v in b.fields:
            s += (f'  {k} {v}' if v != '' else f'  {k}') + nl
        s += '}' + nl
        out.append(s)
    return ''.join(out) + of.tail
