"""Text inside the game program (SLUS_200.56): mission titles, briefings and objectives.

The text is plain NUL-terminated strings (4-byte aligned) in .rodata, in five
languages one after another (English, Spanish, French, Italian, German). The
same block is compiled into the program 12 times (one copy per source file that
includes it); edits are applied to every copy, by position.

Mission block layout (verified on all copies):
    title line 1 x5 languages, title line 2 x5, the number ('01'..), then every
    briefing / objective line as English + 4 translations, then the next mission.

A string can be changed to anything that fits in the space it already has in
every copy (its length up to the next string, minus the terminating 0), because
the program points at each string by address.
"""
import re
import struct

LANGS = ('English', 'Spanish', 'French', 'Italian', 'German')
# English mission names read off the title strings (labels only; the title strings
# themselves are edited like any other line)
MISSION_NAMES = ['Test Track License', 'Dragon Strike', 'Canal Route', 'Swamp Venom', 'Double Vision',
                 'Columbian Extract', 'IES Testing Facility', 'Escort Service', 'German Blitz', 'Terrorist Lock Down',
                 'French Kiss', 'Locked Keys', 'Venetian Blind', 'Eye of the Storm']
START = b'TEST TRACK\0'


def _strings(d, start, end):
    """[(offset, text)] of NUL-terminated strings in d[start:end] (any non-NUL bytes)."""
    out = []
    o = start
    while o < end:
        while o < end and d[o] == 0:
            o += 1
        if o >= end:
            break
        e = d.index(b'\0', o)
        out.append((o, d[o:e].decode('latin1')))
        o = e + 1
    return out


def _rodata(d):
    shoff = struct.unpack_from('<I', d, 0x20)[0]
    shn, shstr = struct.unpack_from('<HH', d, 0x30)
    secs = [struct.unpack_from('<IIIIII', d, shoff + 40 * i) for i in range(shn)]
    so = secs[shstr][4]
    for s in secs:
        if d[so + s[0]:so + s[0] + 8] == b'.rodata\0':
            return s[4], s[4] + s[5]
    raise ValueError('no .rodata')


def block_copies(d):
    """Start offsets of every copy of the mission text block."""
    lo, hi = _rodata(d)
    out = []
    for m in re.finditer(re.escape(START), d[lo:hi]):
        o = lo + m.start()
        if d[o - 1] == 0:
            out.append(o)
    return out


WORDS = {
    'en': {'one', 'around', 'lap', 'earn', 'status', 'begin', 'official', 'field', 'work', 'new', 'it', 'an', 'as',
           'test', 'training', 'facility', 'complete', 'mission', 'enemy', 'nostra', 'satcoms', 'possible', 'must',
           'the', 'and', 'all', 'destroy', 'with', 'to', 'of', 'in', 'at', 'on', 'for', 'into', 'then', 'find',
           'escort', 'disable', 'avoid', 'track', 'locate', 'is', 'are', 'has', 'have', 'your', 'you', 'its', 'activate',
           'shoot', 'place', 'clear', 'minimize', 'navigate', 'trucks', 'towers', 'bombs', 'targets', 'base'},
    'es': {'los', 'las', 'de', 'el', 'del', 'todos', 'todas', 'con', 'en', 'y', 'la', 'una', 'un', 'destruye', 'para', 'que'},
    'fr': {'les', 'des', 'le', 'la', 'de', 'du', 'et', 'tous', 'toutes', 'avec', 'dans', 'pour', 'un', 'une', 'au'},
    'it': {'il', 'di', 'tutti', 'tutte', 'gli', 'della', 'del', 'con', 'e', 'per', 'un', 'una', 'distruggi', 'i'},
    'de': {'der', 'die', 'das', 'und', 'alle', 'mit', 'den', 'dem', 'auf', 'zu', 'ein', 'eine', 'im', 'zerstören'},
}


def language(text):
    """Best guess: 'en', 'es', 'fr', 'it', 'de' or '' (unknown) for one line."""
    t = text.lower()
    if re.search(r'[à-ÿ]', t):
        if re.search(r'[äöüß]', t):
            return 'de'
        if re.search(r'[ñáíóú]', t):
            return 'es'
        if re.search(r'[èêâîçëï]', t):
            return 'fr'
    words = re.findall(r"[a-zà-ÿ']+", t)
    best, score = '', 0
    for lang, vocab in WORDS.items():
        sc = sum(1 for w in words if w in vocab)
        if sc > score:
            best, score = lang, sc
    return best


def _parse_block(d, start):
    """-> (missions, strings): missions = [{'number', 'first', 'last'}] (string index ranges)."""
    strs = _strings(d, start, start + 60000)
    nums = []
    for i, (o, s) in enumerate(strs):
        if re.fullmatch(r'\d\d', s) and int(s) == len(nums) + 1:
            nums.append(i)
    missions = []
    for k, ni in enumerate(nums):
        first = max(0, ni - 10) if k == 0 else missions[-1]['last']
        if k + 1 < len(nums):
            # the next mission's title is the run of strings before its number
            last = nums[k + 1] - 10
            last = max(last, ni + 1)
        else:
            last = ni + 1
            while last < len(strs) and re.search(r'[A-Za-z]', strs[last][1]) and last - ni < 220:
                last += 1
        missions.append({'number': strs[ni][1], 'num_index': ni, 'first': first, 'last': last})
    return missions, strs


class GameText:
    """Mission text, edited by exact text: a change goes to every copy of that
    string in .rodata (the block is compiled in 12 times)."""

    def __init__(self, d):
        self.d = bytes(d)
        self.copies = block_copies(d)
        if not self.copies:
            raise ValueError('mission text not found in the program')
        self.missions, self.strs = _parse_block(d, self.copies[0])
        lo, hi = _rodata(d)
        self.lo, self.hi = lo, hi
        self.index = {}
        for o, t in _strings(d, lo, hi):
            self.index.setdefault(t, []).append(o)

    def room(self, text):
        rooms = []
        for o in self.index.get(text, []):
            e = o + len(text.encode('latin1')) + 1
            while e < self.hi and self.d[e] == 0 and (e - o) % 4:
                e += 1
            rooms.append(e - o - 1)
        return min(rooms) if rooms else len(text)

    def to_json(self):
        out = []
        for m in self.missions:
            lines = []
            for i in range(m['first'], m['last']):
                t = self.strs[i][1]
                if i == m['num_index']:
                    continue
                lines.append({'text': t, 'lang': language(t), 'room': self.room(t), 'copies': len(self.index.get(t, [])),
                              'title': i < m['num_index']})
            k = int(m['number']) - 1
            name = MISSION_NAMES[k] if 0 <= k < len(MISSION_NAMES) else ''
            out.append({'number': m['number'], 'name': name, 'lines': lines})
        return {'missions': out, 'copies': len(self.copies)}

    def replace(self, old, new):
        offs = self.index.get(old)
        if not offs:
            raise ValueError('text not found: ' + old)
        if len(new.encode('latin1')) > self.room(old):
            raise ValueError(f'"{new}" is too long: this line has room for {self.room(old)} characters')
        self.d = replace_all(self.d, offs, old, new)
        self.index.setdefault(new, []).extend(offs)
        del self.index[old]
        return self.d


def search(d, query, limit=400):
    """Any string in .rodata/.data containing query (case-insensitive), grouped by
    text: [{'text', 'offsets', 'room'}] - for text outside the mission block."""
    lo, hi = _rodata(d)
    q = query.lower().encode('latin1')
    found = {}
    for o, t in _strings(d, lo, hi):
        if q in t.lower().encode('latin1') and len(t) >= 2:
            found.setdefault(t, []).append(o)
    out = []
    for t, offs in found.items():
        rooms = []
        for o in offs:
            e = o + len(t.encode('latin1')) + 1
            while e < hi and d[e] == 0 and (e - o) % 4:
                e += 1
            rooms.append(e - o - 1)
        out.append({'text': t, 'offsets': offs, 'room': min(rooms)})
        if len(out) >= limit:
            break
    return out


def replace_all(d, offsets, old, new):
    """Write new over old at each offset (must fit the 4-byte-aligned slot)."""
    d = bytearray(d)
    ob, nb = old.encode('latin1'), new.encode('latin1')
    for o in offsets:
        if bytes(d[o:o + len(ob)]) != ob:
            raise ValueError('the program changed under this text; reload')
        n = max(len(ob), len(nb)) + 1
        d[o:o + n] = nb + b'\0' * (n - len(nb))
    return bytes(d)
