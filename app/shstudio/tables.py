"""The small text tables: DAMAGE.TXT, TARGET.TXT, NPC*.TXT, PFX*.TXT.

Every parser keeps the original lines; writing regenerates only the lines whose
values changed, so an untouched file comes back byte-identical.
"""
import re

NUM = re.compile(r'-?\d+(?:\.\d+)?')


def _nl(text):
    return '\r\n' if '\r\n' in text else '\n'


def _retoken(line, new_values):
    """Replace the numeric tokens before '//' in `line` with new_values,
    keeping each token's column (right-aligned to its old width)."""
    head, sep, tail = line.partition('//')
    out, last, i = [], 0, 0
    for m in NUM.finditer(head):
        out.append(head[last:m.start()])
        old = m.group()
        if i < len(new_values):
            new = new_values[i]
            # absorb spaces on the left when the new token is longer
            if len(new) > len(old):
                prev = ''.join(out)
                grow = len(new) - len(old)
                strip = len(prev) - len(prev.rstrip(' '))
                take = min(grow, max(0, strip - 1))
                out = [prev[:len(prev) - take]]
            else:
                new = new.rjust(len(old))
            out.append(new)
        else:
            out.append(old)
        last = m.end()
        i += 1
    out.append(head[last:])
    return ''.join(out) + sep + tail


def fmt_num(v, like='0.0'):
    v = float(v)
    if '.' not in like:
        return str(int(round(v)))
    dec = len(like.split('.')[1])
    return f'{v:.{dec}f}'


# ------------------------------------------------------------------ DAMAGE.TXT

WEAPON_HINTS = {
    'B_TK': 'bullet (tank?)', 'B_EN': 'enemy bullet', 'B_09': 'machine gun, level 1',
    'B_15': 'machine gun, level 2', 'B_25': 'machine gun, level 3', 'MORT': 'mortar',
    'MI_1': 'missile 1', 'MI_2': 'missile 2', 'MI_E': 'enemy missile', 'MI_S': 'missile S',
    'TORP': 'torpedo', 'R_BL': 'barrel R', 'S_BL': 'barrel S', 'SD_BL': 'barrel SD',
    'R_ME': 'mine R', 'EMP': 'EMP', 'EMPG': 'EMP G', 'EMPE': 'EMP E', 'RAIL': 'rail gun',
    'TRKR': 'tracker', 'SCNR': 'scanner', 'LSRT': 'laser T', 'LSRG': 'laser G',
    'LSRB': 'laser B', 'L_MI': 'L missile', 'W_MI': 'W missile', 'BRRL': 'barrel',
    'BOMB': 'bomb', 'FLAME': 'flame', 'SMKE': 'smoke', 'OIL': 'oil slick',
}


def parse_damage(text):
    nl = _nl(text)
    lines = text.split(nl)
    head = lines[0]
    cols = head.lstrip('/').split()
    # the last two header words are ENEMY HITPOINTS (a comment column)
    weapons = [c for c in cols if c not in ('ENEMY', 'HITPOINTS')]
    rows = []
    for i, ln in enumerate(lines[1:], start=1):
        if '//' not in ln:
            continue
        head_part, _, comment = ln.partition('//')
        vals = NUM.findall(head_part)
        if not vals:
            continue
        cparts = comment.split()
        rows.append({'line': i, 'values': vals,
                     'enemy': cparts[0] if cparts else '',
                     'note': ' '.join(cparts[1:])})
    return {'weapons': weapons, 'rows': rows, 'hints': WEAPON_HINTS}


def write_damage(text, rows):
    nl = _nl(text)
    lines = text.split(nl)
    orig = {r['line']: r for r in parse_damage(text)['rows']}
    for r in rows:
        o = orig.get(r['line'])
        if not o:
            continue
        new = [fmt_num(v, like=o['values'][k] if k < len(o['values']) else '0.0')
               for k, v in enumerate(r['values'])]
        if [float(x) for x in new] != [float(x) for x in o['values']]:
            lines[r['line']] = _retoken(lines[r['line']], new)
    return nl.join(lines)


# ------------------------------------------------------------------ TARGET.TXT

def parse_targets(text):
    nl = _nl(text)
    lines = text.split(nl)
    out, cur = [], None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if cur is None:
            if s.endswith('{'):
                cur = {'header': s[:-1].strip(), 'start': i, 'fields': []}
            continue
        if s == '}':
            cur['end'] = i
            out.append(cur)
            cur = None
        elif s:
            k, _, v = s.partition(' ')
            cur['fields'].append({'line': i, 'key': k, 'value': v.strip()})
    return out


def write_targets(text, blocks):
    nl = _nl(text)
    lines = text.split(nl)
    orig = parse_targets(text)
    origf = {f['line']: f for b in orig for f in b['fields']}
    for b in blocks:
        for f in b['fields']:
            o = origf.get(f['line'])
            if o and o['value'] != str(f['value']).strip():
                indent = lines[f['line']][:len(lines[f['line']]) - len(lines[f['line']].lstrip())]
                lines[f['line']] = f"{indent}{o['key']} {str(f['value']).strip()}"
    return nl.join(lines)


# ------------------------------------------------------------------ NPC*.TXT

def parse_npc(text):
    nl = _nl(text)
    rows = []
    for ln in text.split(nl):
        p = ln.split()
        if len(p) >= 3 and NUM.fullmatch(p[2]):
            rows.append({'category': p[0], 'type': p[1], 'count': int(p[2])})
    return rows


def write_npc(text, rows):
    """NPC lists are rewritten whole (rows may be added or removed)."""
    nl = _nl(text) if text else '\n'
    if [(r['category'], r['type'], int(r['count'])) for r in parse_npc(text)] == \
       [(r['category'], r['type'], int(r['count'])) for r in rows]:
        return text
    out = [f"{r['category']:<10} {r['type']:<16} {int(r['count'])}" for r in rows]
    end = nl if text.endswith(nl) else ''
    return nl.join(out) + end if out else '\n'


# ------------------------------------------------------------------ PFX*.TXT

def parse_pfx(text):
    nl = _nl(text)
    rows = []
    for i, ln in enumerate(text.split(nl)):
        m = re.match(r'^\s*(\d+)\s*//\s*(\S+)', ln)
        if m:
            rows.append({'line': i, 'count': int(m.group(1)), 'name': m.group(2)})
    return rows


def write_pfx(text, rows):
    nl = _nl(text)
    lines = text.split(nl)
    orig = {r['line']: r for r in parse_pfx(text)}
    for r in rows:
        o = orig.get(r['line'])
        if o and int(r['count']) != o['count']:
            lines[r['line']] = _retoken(lines[r['line']], [str(int(r['count']))])
    return nl.join(lines)
