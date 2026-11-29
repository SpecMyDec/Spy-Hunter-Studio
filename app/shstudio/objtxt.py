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

# multi-word keys used by the game
MULTI = ('Attack Distance',)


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
