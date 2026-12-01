"""Objectives per level: any level can use any objective of the game.
(research/objectives.md: static RE of SLUS_200.56.)

How the game does it. Every level class has objectiveComplete(id, player) (vtable +0x14):
waypoints, SatComs, kills, tracker / EMP hits and a few scripts send it an integer id (the
Objective value of the object). The class counts ids in its own counters and calls
ShPlayer::objComplete(slot) / objFailed(slot) (slot 0 = the primary objective); "avoid"
objectives are completed up front in initEntities (vtable +0xb4) and failed later. The pause
and review screens list the char*[] at level+4; the briefing cards (ShMenu5::buildStatus)
copy the texts in; three count functions say how many a level has.

The patch (only when a level has its own list; built from settings at ISO build time):
* GATES on objComplete / objFailed: while a customized level is played, the class's own
  calls are moved to the slot the user gave that objective, or dropped when it is not on.
  Calls made by this patch (OWN) go through unchanged.
* objectiveComplete of a customized level -> OC: snapshot of the HUD message state, the
  class's own function (doors, mines, timers, its own objectives all still run), the HUD
  put back when the id only belongs to objectives that were switched off, then the TABLE
  objectives (ones from other levels): count / avoid / reach-unless, with the game's HUD
  words and "N LEFT" lines.
* initEntities -> IE: the class's own, then counters cleared, table "avoid" objectives
  completed, the text list at level+4 built (the game's 5-language texts or own text).
* Briefing cards and the three count functions follow the list.

Caves: the last 2 KB of ShMSetupState::addMenu (playercar.py's code cave keeps clear of it)
for the code and ShPlayer::addMenu for the data: debug-menu builders the release game never
calls (vtable entries only, like the other caves)."""
import struct

from . import hitpoints
from .mips import Asm, hi_lo

CODE_SIZE = 0x800
CODE = 0x197688 + 11376 - CODE_SIZE                # the end of playercar.py's cave (ShMSetupState::addMenu)
DATA, DATA_SIZE = 0x1c7438, 1492                   # ShPlayer::addMenu
LEVEL_CODES = ['TEST', 'PG1', 'GE1', 'VE1', 'KW1', 'FR1', 'PAN1', 'PG2', 'EN2', 'GE2', 'PAN2', 'FR2', 'KW2', 'VE2', 'MID']
MAX_SLOTS = 7                       # the briefing card and the status grid show 7

# level id -> (vtable, objectiveComplete, initEntities)
CLASSES = {
    1: (0x4450f8, 0x1cda30, 0x1c96c0), 2: (0x3db648, 0x131ac0, 0x131548), 3: (0x4551a0, 0x1ec848, 0x1ec090),
    4: (0x3eac40, 0x14ec70, 0x14ea40), 5: (0x3cd068, 0x12b6d0, 0x12b160), 6: (0x429920, 0x19eef0, 0x19e118),
    7: (0x445028, 0x1d1f90, 0x1cf3b0), 8: (0x3c0ba8, 0x127f40, 0x1235a8), 9: (0x3db578, 0x133728, 0x132a00),
    10: (0x429850, 0x1a1160, 0x1a0520), 11: (0x3ccf98, 0x12d608, 0x12cba0), 12: (0x3eab70, 0x150728, 0x14fe98),
    13: (0x4550d0, 0x1ee5a8, 0x1ed960), 14: (0x411718, 0x191bd0, 0x1906a0),
}
VT_OC, VT_IE = 0x14, 0xb4

OBJCOMPLETE, OBJFAILED = 0x1c63d0, 0x1c6560
OC_ORIG = (0x27bdffd0, 0xffbf0020)               # addiu sp,sp,-0x30 ; sd ra,0x20(sp)
OF_ORIG = (0x00052880, 0x00852021)               # sll a1,a1,2 ; addu a0,a0,a1
COUNT_FUNCS = [(0x12e748, 'a0'), (0x175ac8, 'a1'), (0x195ec0, 'a1')]   # 80 bytes each
COUNT_SIZE = 80
M5_CALL, M5_BUILD = 0x180e84, 0x177350           # ShMenu5 ctor: jal buildStatus
M5_CARDS, CARD_N, CARD_TXT, CARD_STEP = 0x5e4, 0x28c, 0x290, 0x64
GGAME, GLANG = 0x356258, 0x356244
SPRINTF, STRCPY, ELAPSED = 0x304208, 0x304878, 0x12f7d0
HUD_WORD, HUD_LEFT, HUD_TIME, FMT_LEFT = 0x361958, 0x361990, 0x3617c0, 0x3db240
LV_DONE, LV_FAIL, LV_PLAYER = 0x2e38, 0x2e3c, 0x2304   # level + 0x10000 + ...

# data cave layout
OWN, SNAP_DONE, SNAP_FAIL, SNAP_TIME = 0x00, 0x08, 0x0c, 0x10
TXT, CNT, STATE = 0x14, 0x34, 0x54                # 8 words each
BUF1, BUF2, BUFW = 0x74, 0xa4, 12                 # 12 words of each HUD buffer
ORIG_OC, ORIG_IE, LVTAB = 0xd4, 0x110, 0x14c      # 15 words each
RECS = 0x188

COUNT, AVOID, REACH = 0, 1, 2
# -------------------------------------------------------------- the game's objectives
# HUD words / "left" lines and objective texts: 5-language pointer tables (first copies)
W = {'EMP': 0x34a5b0, 'EMP_LEFT': 0x34a5c8, 'LASER': 0x34a5e0, 'CIV': 0x34a5f8, 'ROCKET': 0x34a628,
     'TRACKER': 0x34a670, 'BARREL': 0x34a688, 'SATCOM': 0x34a6a0, 'BOMBS_LEFT': 0x34a6d0, 'SATCOMS_LEFT': 0x34a6e8,
     'COMM_TOWERS_LEFT': 0x34a700, 'TRUCKS_LEFT': 0x34a748, 'TOWERS_LEFT': 0x34a778, 'TT_LEFT': 0x34a790,
     'GEN_LEFT': 0x34a7a8, 'SCUD_LEFT': 0x34a850, 'PROTO_LEFT': 0x34a868, 'LAUNCHERS_LEFT': 0x34a880,
     'HARR_LEFT': 0x34a898, 'TARGETS_LEFT': 0x34a8c8, 'NUC_SUB': 0x34a940, 'SCOUT_SUB': 0x34a958,
     'SCOUT_SUBS_LEFT': 0x34a970, 'HELICOPTER': 0x34a9d0, 'TRUCK': 0x34a9e8, 'TOWER': 0x34aa30, 'BOMB': 0x34aa48,
     'BASE': 0x34aa78, 'TARGET': 0x34aa90, 'GENERATOR': 0x34aaa8, 'TRANSMITTER': 0x34aac0,
     'TRANSMITTER_LEFT': 0x34aad8, 'INTERCEPTOR': 0x34ab08, 'COMM_TOWER': 0x34ab38, 'PROTOTYPE': 0x34ab50,
     'LAUNCHER': 0x34ab68, 'HARRIER': 0x34ab80, 'SCUD': 0x34abe0, 'OUTPOST': 0x34abf8}


def _o(key, text, owners, kind=None, ids=None, fail=None, need=1, word=None, left=None, edit=None, hud=(), note=''):
    return {'key': key, 'text_tab': text, 'owners': owners, 'kind': kind, 'ids': ids, 'fail': fail, 'need': need,
            'word': word, 'left': left, 'edit': edit, 'hud': list(hud), 'generic': kind is not None, 'note': note}


# kind None = only in its own level (its own script). edit: 'id' = the Objective value can be
# changed (a range moves with it), 'emp' = 240..244 (fail = id + 5).
CATALOG = [
    _o('pg_targets', 0x34c988, {'PG1': 0}, COUNT, (0, 0), None, 9, 'TARGET', 'TARGETS_LEFT', 'id'),
    _o('pg2_targets', 0x34d360, {'PG2': 0}, hud=(0, 1, 2, 3, 43), note='Proving Grounds 2 targets (ids 0-3 and 43)'),
    _o('slalom', 0x34c9a0, {'PG1': 1, 'PG2': 1}, hud=range(54, 82), note='the ordered slalom gates of the Proving Grounds'),
    _o('barrels', 0x34c9b8, {'PG1': 2, 'PG2': 2}, AVOID, (85, 87), None, 1, 'BARREL', None, None,
       note='fails when a barrel (Objective 85) is hit'),
    _o('satcoms', 0x34c9d0, {'PG1': 3, 'GE1': 2, 'VE1': 2, 'KW1': 1, 'FR1': 1, 'PAN1': 2}, COUNT, (25, 29), None, 4,
       'SATCOM', 'SATCOMS_LEFT', 'id', note='SatComs with these Objective values'),
    _o('pg_boats', 0x34c9e8, {'PG1': 4}, COUNT, (20, 20), (40, 42), 3, 'TRACKER', 'TT_LEFT', None,
       note='Tracker hits on Objective 20 (killing one fails it); needs the Tracker weapon'),
    _o('jump50', 0x34ca00, {'PG1': 5}, hud=(84, 95, 96), note='the turbo jump of the Proving Grounds'),
    _o('pg1_civ', 0x34ca18, {'PG1': 6}, hud=(35,), note='Proving Grounds civilians'),
    _o('pg2_emp', 0x34d3a8, {'PG2': 3}, COUNT, (244, 244), (249, 249), 3, 'EMP', 'EMP_LEFT', 'emp',
       note='EMP hits (destroying one fails it); needs an EMP weapon'),
    _o('lasers', 0x34d3c0, {'PG2': 4}, AVOID, (54, 54), None, 1, 'LASER', None, 'id',
       note='fails when a Waypoint with this Objective is driven through'),
    _o('jump75', 0x34d3d8, {'PG2': 5}, hud=(84, 95, 96), note='the turbo jump of the Proving Grounds'),
    _o('pg2_civ', 0x34d3f0, {'PG2': 6}, hud=(35, 44), note='Proving Grounds civilians'),
    _o('dragonfly', 0x34cb68, {'GE1': 0}, COUNT, (1, 1), None, 1, 'HELICOPTER', None, 'id'),
    _o('ge1_trucks', 0x34cb80, {'GE1': 1}, COUNT, (2, 2), None, 5, 'TRUCK', 'TRUCKS_LEFT', 'id'),
    _o('civ_min', 0x34cbb0, {'GE1': 3, 'VE1': 3, 'KW1': 3, 'FR1': 3, 'PAN1': 3}, AVOID, (251, 251), None, 6, 'CIV', None,
       None, note='fails at the 6th civilian killed'),
    _o('sat_trucks', 0x34cd00, {'VE1': 0}, COUNT, (0, 0), None, 5, 'TRUCK', 'TRUCKS_LEFT', 'id'),
    _o('cargo_ships', 0x34cd18, {'VE1': 1}, COUNT, (20, 20), (40, 42), 3, 'TRACKER', 'TT_LEFT', None,
       note='Tracker hits on Objective 20; needs the Tracker weapon'),
    _o('control_towers', 0x34ce98, {'KW1': 0}, COUNT, (0, 6), None, 7, 'TOWER', 'TOWERS_LEFT', 'id'),
    _o('kw1_trucks', 0x34cec8, {'KW1': 2}, COUNT, (20, 20), (40, 42), 3, 'TRACKER', 'TT_LEFT', None,
       note='Tracker hits on Objective 20; needs the Tracker weapon'),
    _o('g6155', 0x34d030, {'FR1': 0}, COUNT, (2, 2), None, 1, 'INTERCEPTOR', None, 'id'),
    _o('fr1_towers', 0x34d060, {'FR1': 2}, COUNT, (0, 0), None, 5, 'COMM_TOWER', 'COMM_TOWERS_LEFT', 'id'),
    _o('escort_truck', 0x34d1c8, {'PAN1': 0}, hud=(252, 280), note='the convoy truck set up by Panama 1'),
    _o('prototypes', 0x34d1e0, {'PAN1': 1}, COUNT, (0, 0), None, 3, 'PROTOTYPE', 'PROTO_LEFT', 'id'),
    _o('escort_agents', 0x34d540, {'EN2': 0}, hud=(252, 280), note='the boat set up by England'),
    _o('power_module', 0x34d558, {'EN2': 1}, COUNT, (0, 0), None, 1, 'BASE', None, 'id'),
    _o('bombs5', 0x34d570, {'EN2': 2}, COUNT, (240, 240), (245, 245), 5, 'BOMB', 'BOMBS_LEFT', 'emp',
       note='EMP hits; needs an EMP weapon'),
    _o('civ_none', 0x34d588, {'EN2': 3, 'GE2': 4, 'PAN2': 3, 'FR2': 5, 'KW2': 3, 'VE2': 3, 'MID': 3}, AVOID, (251, 251),
       None, 1, 'CIV', None, None, note='fails at the first civilian killed'),
    _o('escape', 0x34d6d8, {'GE2': 0}, hud=(131,), note='the warehouse timer of Germany 2'),
    _o('scan_trucks', 0x34d6f0, {'GE2': 1}, COUNT, (43, 43), (44, 44), 3, 'TRUCK', 'TRUCKS_LEFT', None,
       note='kills of Objective 23 objects (24 = decoys, killing one fails it)'),
    _o('ge2_towers', 0x34d708, {'GE2': 2}, COUNT, (0, 0), None, 3, 'COMM_TOWER', 'COMM_TOWERS_LEFT', 'id'),
    _o('bombs3', 0x34d720, {'GE2': 3}, COUNT, (240, 240), (245, 245), 3, 'BOMB', 'BOMBS_LEFT', 'emp',
       note='EMP hits; needs an EMP weapon'),
    _o('missiles', 0x34d888, {'PAN2': 0}, COUNT, (0, 2), None, 3, 'LAUNCHER', 'LAUNCHERS_LEFT', 'id', hud=(50, 51, 52)),
    _o('pan2_towers', 0x34d8a0, {'PAN2': 1}, COUNT, (6, 6), None, 6, 'COMM_TOWER', 'COMM_TOWERS_LEFT', 'id'),
    _o('harriers', 0x34d8b8, {'PAN2': 2}, COUNT, (7, 7), None, 4, 'HARRIER', 'HARR_LEFT', 'id'),
    _o('race_bomb', 0x34da20, {'FR2': 0}, hud=(60, 240, 245), note='the bomb timer of France 2'),
    _o('secret_base', 0x34da38, {'FR2': 1}, REACH, (61, 61), (55, 55), 1, 'BASE', None, None,
       note='Waypoint 61 completes it unless a Waypoint 55 (laser) came first'),
    _o('containers', 0x34da50, {'FR2': 2}, hud=(0, 5), note='the chemical containers of France 2'),
    _o('fr2_towers', 0x34da68, {'FR2': 3}, COUNT, (1, 1), None, 3, 'COMM_TOWER', 'COMM_TOWERS_LEFT', 'id'),
    _o('fr2_trucks', 0x34da80, {'FR2': 4}, COUNT, (2, 2), None, 5, 'TRUCK', 'TRUCKS_LEFT', 'id'),
    _o('generators', 0x34dbe8, {'KW2': 0}, COUNT, (240, 240), (245, 245), 3, 'GENERATOR', 'GEN_LEFT', 'emp',
       note='EMP hits; needs an EMP weapon'),
    _o('loaded_trucks', 0x34dc00, {'KW2': 1}, COUNT, (43, 43), (44, 44), 4, 'TRUCK', 'TRUCKS_LEFT', None,
       note='kills of Objective 23 objects (24 = decoys, killing one fails it)'),
    _o('transmitters', 0x34dc18, {'KW2': 2}, COUNT, (0, 0), None, 6, 'TRANSMITTER', 'TRANSMITTER_LEFT', 'id'),
    _o('rocket', 0x34dd80, {'VE2': 0}, COUNT, (240, 240), (245, 245), 1, 'ROCKET', None, 'emp',
       note='an EMP hit; needs an EMP weapon'),
    _o('scout_subs', 0x34dd98, {'VE2': 1}, COUNT, (13, 13), None, 7, 'SCOUT_SUB', 'SCOUT_SUBS_LEFT', 'id'),
    _o('nuclear_sub', 0x34ddb0, {'VE2': 2}, COUNT, (241, 242), (246, 247), 1, 'NUC_SUB', None, None,
       note='an EMP hit on Objective 241; needs an EMP weapon'),
    _o('horsemen', 0x34df18, {'MID': 0}, hud=tuple(range(137, 145)) + (240,), note='the shield and horsemen of the Middle East'),
    _o('scuds', 0x34df30, {'MID': 1}, COUNT, (90, 93), None, 4, 'SCUD', 'SCUD_LEFT', 'id'),
    _o('outpost', 0x34df48, {'MID': 2}, COUNT, (244, 244), (249, 249), 1, 'OUTPOST', None, 'emp',
       note='an EMP hit; needs an EMP weapon'),
    # own objectives (any level, own text)
    _o('custom_destroy', None, {}, COUNT, (8, 8), None, 1, 'TARGET', 'TARGETS_LEFT', 'id',
       note='your text: destroy the objects with this Objective value'),
    _o('custom_gate', None, {}, COUNT, (9, 9), None, 1, '=CHECKPOINT', None, 'id',
       note='your text: drive through Waypoints with this Objective value'),
]
BY_KEY = {c['key']: c for c in CATALOG}
CUSTOM_TEXT = {'custom_destroy': 'DESTROY ALL TARGETS', 'custom_gate': 'REACH THE CHECKPOINT'}
# ids a kill sends to objectiveComplete unchanged (15..34 arrive as 40 + id % 5; 100..129 also open doors)
KILL_IDS = set(range(0, 15)) | set(range(35, 45)) | set(range(85, 150)) | set(range(240, 245)) | {280, 337}


def _cstr(elf, va, n=128):
    o = hitpoints.v2o(elf, va)
    return elf[o:elf.index(b'\0', o)].decode('latin1')


def _w(elf, va):
    return struct.unpack_from('<I', elf, hitpoints.v2o(elf, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def text_of(elf, key):
    c = BY_KEY[key]
    if c['text_tab'] is None:
        return CUSTOM_TEXT.get(key, '')
    return _cstr(elf, _w(elf, c['text_tab']))


def own_list(code):
    """The level's own objectives in game order: [catalog key]."""
    out = sorted(((c['owners'][code], c['key']) for c in CATALOG if code in c['owners']))
    return [k for _s, k in out]


def default_rows(code):
    return [{'key': k, 'order': i + 1} for i, k in enumerate(own_list(code))]


def catalog_for(elf, code):
    """Rows for the Level tab: every objective the level can use, its own first."""
    own = own_list(code)
    texts = {c['key']: text_of(elf, c['key']) for c in CATALOG}
    own_texts = {texts[k] for k in own}
    out = []
    for c in CATALOG:
        mine = code in c['owners']
        if not mine and (not c['generic'] or texts[c['key']] in own_texts):
            continue
        out.append({'key': c['key'], 'text': texts[c['key']], 'own': mine, 'generic': c['generic'],
                    'kind': ('count', 'avoid', 'reach')[c['kind']] if c['generic'] else 'script',
                    'ids': list(c['ids']) if c['ids'] else None, 'fail': list(c['fail']) if c['fail'] else None,
                    'need': c['need'], 'edit': c['edit'], 'note': c['note'], 'custom_text': c['text_tab'] is None,
                    'slot': c['owners'].get(code)})
    out.sort(key=lambda r: (not r['own'], r['slot'] if r['own'] else 0))
    return out


def normalize(code, rows):
    """Check a level's list; returns the enabled rows sorted by order, or raises ValueError."""
    rows = [dict(r) for r in rows if r.get('key') in BY_KEY]
    if not rows:
        raise ValueError('Pick at least one objective (the first one is the primary objective).')
    if len(rows) > MAX_SLOTS:
        raise ValueError(f'At most {MAX_SLOTS} objectives per level (the briefing screen shows 7).')
    rows.sort(key=lambda r: (int(r.get('order') or 99), r['key']))
    seen = set()
    for i, r in enumerate(rows):
        c = BY_KEY[r['key']]
        if r['key'] in seen and c['text_tab'] is not None:
            raise ValueError(f'{r["key"]} is listed twice')
        seen.add(r['key'])
        if code not in c['owners'] and not c['generic']:
            raise ValueError(f'"{r["key"]}" runs on its own level\'s script and works only there')
        r['order'] = i + 1
        if code in c['owners']:
            for k in ('id', 'need'):
                r.pop(k, None)
        else:
            if r.get('id') is not None:
                v = int(r['id'])
                if c['edit'] == 'emp' and not 240 <= v <= 244:
                    raise ValueError('EMP objectives use Objective 240 to 244')
                if c['edit'] is None or not 0 <= v <= 0xfff0:
                    r.pop('id')
                else:
                    r['id'] = v
            if r.get('need') is not None:
                r['need'] = max(1, min(99, int(r['need'])))
        if r.get('text'):
            r['text'] = str(r['text']).upper().encode('latin1', 'replace').decode('latin1')[:60]
        else:
            r.pop('text', None)
    return rows


def is_default(code, rows):
    rows = normalize(code, rows)
    return [r['key'] for r in rows] == own_list(code) and not any(r.get('text') for r in rows)


# -------------------------------------------------------------- the patch
def _row_rule(code, r):
    """(kind, need, lo, hi, flo, fhi, word, left) of a table row."""
    c = BY_KEY[r['key']]
    lo, hi = c['ids']
    flo, fhi = c['fail'] if c['fail'] else (0xffff, 0)
    if r.get('id') is not None:
        d = r['id'] - lo
        lo, hi = lo + d, hi + d
        if c['edit'] == 'emp' and c['fail']:
            flo, fhi = flo + d, fhi + d
    need = r.get('need') or c['need']
    word = c['word'][1:] if c['word'].startswith('=') else W[c['word']]     # '=TEXT': a word of our own
    return c['kind'], need, lo, hi, flo, fhi, word, W[c['left']] if c['left'] else 0


def _records(code, rows, strings):
    """The level's data record (bytes; text words that point at strings are patched later)."""
    lid = LEVEL_CODES.index(code)
    own = own_list(code) if lid else []
    mp = [0xff] * 10
    texts, table = [], []
    for slot, r in enumerate(rows):
        c = BY_KEY[r['key']]
        if r.get('text') or c['text_tab'] is None:
            texts.append(('str', r.get('text') or CUSTOM_TEXT.get(r['key'], 'OBJECTIVE')))
        else:
            texts.append(('tab', c['text_tab']))
        if code in c['owners']:
            mp[c['owners'][code]] = slot
        else:
            table.append((slot, _row_rule(code, r)))
    # the HUD of objectives switched off is hidden: their ids (when no objective that is on uses them)
    on_ids = set()
    for r in rows:
        c = BY_KEY[r['key']]
        if code in c['owners']:
            on_ids |= _ids_of(c)
    supp = set()
    for k in own:
        if k not in {r['key'] for r in rows}:
            supp |= _ids_of(BY_KEY[k]) - on_ids
    ranges = []
    for v in sorted(supp):
        if ranges and ranges[-1][1] == v - 1:
            ranges[-1][1] = v
        else:
            ranges.append([v, v])
    return {'n': len(rows), 'map': mp, 'supp': ranges, 'texts': texts, 'table': table}


def _ids_of(c):
    s = set(c['hud'])
    if c['ids']:
        s |= set(range(c['ids'][0], c['ids'][1] + 1))
    if c['fail']:
        s |= set(range(c['fail'][0], c['fail'][1] + 1))
    return s


def _gate(a, name, orig_words, back):
    """objComplete / objFailed entry: own calls and other levels pass, the class's own calls
    are moved to the user's slot (a1) or dropped."""
    a.label(name)
    a.li('t0', DATA)
    a.lw('t1', OWN, 't0')
    a.bne('t1', 'zero', name + '_pass')
    a.nop()
    _currec(a, 't2', name)
    a.beq('t2', 'zero', name + '_pass')
    a.sltiu('t3', 'a1', 10)
    a.beq('t3', 'zero', name + '_pass')
    a.addu('t3', 't2', 'a1')
    a.lbu('a1', 4, 't3')
    a.addiu('t3', 'zero', 0xff)
    a.beq('a1', 't3', name + '_drop')
    a.nop()
    a.label(name + '_pass')
    a.word(orig_words[0])
    a.j(back)
    a.word(orig_words[1])
    a.label(name + '_drop')
    a.jr('ra')
    a.nop()


def _currec(a, dst, tag):
    """dst = this level's record or 0 (multiplayer, other levels). Uses t3, t4."""
    a.lui('t3', hi_lo(GGAME)[0])
    a.lw('t3', hi_lo(GGAME)[1], 't3')
    a.lw('t4', 0x10, 't3')
    a.andi('t4', 't4', 0xf00)
    a.bne('t4', 'zero', tag + '_cr')
    a.move(dst, 'zero')
    a.lw('t4', 0xb24, 't3')
    a.sltiu('t3', 't4', 15)
    a.beq('t3', 'zero', tag + '_cr')
    a.sll('t4', 't4', 2)
    a.li('t3', DATA + LVTAB)
    a.addu('t3', 't3', 't4')
    a.lw(dst, 0, 't3')
    a.label(tag + '_cr')


def _orig(a, dst, table):
    """dst = the class function for the level being played (ORIG_OC / ORIG_IE)."""
    a.lui('t3', hi_lo(GGAME)[0])
    a.lw('t3', hi_lo(GGAME)[1], 't3')
    a.lw('t4', 0xb24, 't3')
    a.sll('t4', 't4', 2)
    a.li('t3', DATA + table)
    a.addu('t3', 't3', 't4')
    a.lw(dst, 0, 't3')


def _build():
    """Code (CODE cave) and data (DATA cave) bytes and the labels."""
    a = Asm(CODE)
    _gate(a, 'g_oc', OC_ORIG, OBJCOMPLETE + 8)
    _gate(a, 'g_of', OF_ORIG, OBJFAILED + 8)

    # ---- resolve(a0 = text word) -> v0 = the string (leaf; t5, t6)
    a.label('resolve')
    a.andi('t5', 'a0', 1)
    a.beq('t5', 'zero', 'res_tab')
    a.lui('t6', hi_lo(GLANG)[0])
    a.jr('ra')
    a.addiu('v0', 'a0', -1)
    a.label('res_tab')
    a.lw('t6', hi_lo(GLANG)[1], 't6')
    a.sll('t6', 't6', 2)
    a.addu('t6', 't6', 'a0')
    a.jr('ra')
    a.lw('v0', 0, 't6')

    # ---- hudcopy(t9 = 0: HUD buffers -> snapshot, 1: back); leaf, t1-t3 t7 t8
    a.label('hudcopy')
    a.li('t1', HUD_WORD)
    a.li('t7', DATA + BUF1)
    a.addiu('t8', 'zero', 2 * BUFW)
    a.label('hc_loop')
    a.bne('t8', 'zero', 'hc_go')
    a.addiu('t2', 'zero', BUFW)
    a.jr('ra')
    a.nop()
    a.label('hc_go')
    a.bne('t8', 't2', 'hc_same')                      # the second buffer
    a.nop()
    a.li('t1', HUD_LEFT)
    a.label('hc_same')
    a.bne('t9', 'zero', 'hc_back')
    a.nop()
    a.lw('t3', 0, 't1')
    a.b('hc_step')
    a.sw('t3', 0, 't7')
    a.label('hc_back')
    a.lw('t3', 0, 't7')
    a.sw('t3', 0, 't1')
    a.label('hc_step')
    a.addiu('t1', 't1', 4)
    a.addiu('t7', 't7', 4)
    a.b('hc_loop')
    a.addiu('t8', 't8', -1)

    # ---- objectiveComplete of a customized level
    a.label('oc')
    a.addiu('sp', 'sp', -0x80)
    a.sd('ra', 0x70, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4', 's5', 's6')):
        a.sd(r, 0x10 * i, 'sp')
    a.move('s0', 'a0')
    a.move('s1', 'a1')
    a.move('s2', 'a2')
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.li('s6', DATA)
    a.lw('t2', LV_DONE, 't0')
    a.sw('t2', SNAP_DONE, 's6')
    a.lw('t2', LV_FAIL, 't0')
    a.sw('t2', SNAP_FAIL, 's6')
    a.li('t3', HUD_TIME)
    a.lw('t2', 0, 't3')
    a.sw('t2', SNAP_TIME, 's6')
    a.jal('hudcopy')
    a.move('t9', 'zero')                              # HUD -> snapshot
    _orig(a, 't9', ORIG_OC)
    a.move('a0', 's0')
    a.move('a1', 's1')
    a.jalr('t9')
    a.move('a2', 's2')
    _currec(a, 's3', 'oc')
    a.beq('s3', 'zero', 'oc_out')
    a.nop()
    # hide the HUD of objectives switched off
    a.lbu('t0', 2, 's3')                              # ranges
    a.addiu('t1', 's3', 16)
    a.label('oc_supp')
    a.beq('t0', 'zero', 'oc_tab')
    a.nop()
    a.lhu('t2', 0, 't1')
    a.lhu('t3', 2, 't1')
    a.slt('t4', 's1', 't2')
    a.bne('t4', 'zero', 'oc_supp_next')
    a.slt('t4', 't3', 's1')
    a.bne('t4', 'zero', 'oc_supp_next')
    a.nop()
    # put the HUD back
    a.lui('t0', 1)
    a.addu('t0', 's0', 't0')
    a.lw('t2', SNAP_DONE, 's6')
    a.sw('t2', LV_DONE, 't0')
    a.lw('t2', SNAP_FAIL, 's6')
    a.sw('t2', LV_FAIL, 't0')
    a.lw('t2', SNAP_TIME, 's6')
    a.li('t3', HUD_TIME)
    a.sw('t2', 0, 't3')
    a.jal('hudcopy')
    a.addiu('t9', 'zero', 1)                          # snapshot -> HUD
    a.b('oc_tab')
    a.nop()
    a.label('oc_supp_next')
    a.addiu('t0', 't0', -1)
    a.b('oc_supp')
    a.addiu('t1', 't1', 4)
    # the table objectives: s4 = row, s5 = row index
    a.label('oc_tab')
    a.lbu('t0', 2, 's3')
    a.lbu('t1', 0, 's3')
    a.addu('t0', 't0', 't1')
    a.sll('t0', 't0', 2)
    a.addu('s4', 's3', 't0')
    a.addiu('s4', 's4', 16)                           # past ranges and texts
    a.move('s5', 'zero')
    a.label('oc_row')
    a.lbu('t0', 1, 's3')
    a.slt('t1', 's5', 't0')
    a.beq('t1', 'zero', 'oc_out')
    a.sll('t2', 's5', 2)
    a.addu('t2', 's6', 't2')
    a.lw('t3', STATE, 't2')
    a.bne('t3', 'zero', 'oc_next')
    a.lbu('t4', 0, 's4')                              # kind
    a.lhu('t5', 8, 's4')                              # fail lo / hi
    a.lhu('t6', 10, 's4')
    a.slt('t7', 's1', 't5')
    a.bne('t7', 'zero', 'oc_nofail')
    a.slt('t7', 't6', 's1')
    a.bne('t7', 'zero', 'oc_nofail')
    a.addiu('t7', 'zero', AVOID)
    a.bne('t4', 't7', 'oc_fail')                      # COUNT / REACH: fail id -> failed
    a.nop()
    a.label('oc_nofail')
    a.lhu('t5', 4, 's4')
    a.lhu('t6', 6, 's4')
    a.slt('t7', 's1', 't5')
    a.bne('t7', 'zero', 'oc_next')
    a.slt('t7', 't6', 's1')
    a.bne('t7', 'zero', 'oc_next')
    a.addiu('t7', 'zero', REACH)
    a.beq('t4', 't7', 'oc_done')
    a.lw('t3', CNT, 't2')
    a.addiu('t3', 't3', 1)
    a.sw('t3', CNT, 't2')
    a.lbu('t5', 1, 's4')                              # need
    a.slt('t6', 't3', 't5')
    a.bne('t6', 'zero', 'oc_progress')
    a.addiu('t7', 'zero', AVOID)
    a.beq('t4', 't7', 'oc_fail')
    a.nop()
    a.b('oc_done')
    a.nop()
    a.label('oc_progress')
    a.beq('t4', 't7', 'oc_next')                      # AVOID: a strike
    a.lw('t0', 16, 's4')                              # left line
    a.beq('t0', 'zero', 'oc_next')
    a.nop()
    a.lui('t0', hi_lo(GGAME)[0])
    a.jal(ELAPSED)
    a.lw('a0', hi_lo(GGAME)[1], 't0')
    a.lif('f1', 1.0)
    a.add_s('f0', 'f0', 'f1')
    a.li('t0', HUD_TIME)
    a.swc1('f0', 0, 't0')
    a.jal('resolve')
    a.lw('a0', 16, 's4')
    a.move('a3', 'v0')
    a.sll('t2', 's5', 2)
    a.addu('t2', 's6', 't2')
    a.lw('t3', CNT, 't2')
    a.lbu('t5', 1, 's4')
    a.subu('a2', 't5', 't3')
    a.li('a0', HUD_LEFT)
    a.li('a1', FMT_LEFT)
    a.jal(SPRINTF)
    a.nop()
    a.b('oc_next')
    a.nop()
    # done / failed: the HUD word, the flag, the player's slot (OWN)
    for kind, flag, fn in (('done', LV_DONE, OBJCOMPLETE), ('fail', LV_FAIL, OBJFAILED)):
        a.label(f'oc_{kind}')
        a.sll('t2', 's5', 2)
        a.addu('t2', 's6', 't2')
        a.addiu('t3', 'zero', 1)
        a.sw('t3', STATE, 't2')
        a.jal('resolve')
        a.lw('a0', 12, 's4')
        a.move('a1', 'v0')
        a.li('a0', HUD_WORD)
        a.jal(STRCPY)
        a.nop()
        a.lui('t0', 1)
        a.addu('t0', 's0', 't0')
        a.addiu('t3', 'zero', 1)
        a.sw('t3', flag, 't0')
        a.sw('t3', OWN, 's6')
        a.lw('a0', LV_PLAYER, 't0')
        a.lbu('a1', 2, 's4')                          # the slot
        a.jal(fn)
        a.addiu('a2', 'zero', 1)
        a.sw('zero', OWN, 's6')
        a.b('oc_next')
        a.nop()
    a.label('oc_next')
    a.addiu('s5', 's5', 1)
    a.b('oc_row')
    a.addiu('s4', 's4', 20)
    a.label('oc_out')
    a.ld('ra', 0x70, 'sp')
    for i, r in enumerate(('s0', 's1', 's2', 's3', 's4', 's5', 's6')):
        a.ld(r, 0x10 * i, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x80)

    # ---- initEntities of a customized level
    a.label('ie')
    a.addiu('sp', 'sp', -0x40)
    a.sd('ra', 0x30, 'sp')
    a.sd('s0', 0, 'sp')
    a.sd('s1', 0x10, 'sp')
    a.sd('s2', 0x20, 'sp')
    a.move('s0', 'a0')
    _orig(a, 't9', ORIG_IE)
    a.jalr('t9')
    a.nop()
    _currec(a, 's1', 'ie')
    a.beq('s1', 'zero', 'ie_out')
    a.li('s2', DATA)
    for k in range(8):
        a.sw('zero', CNT + 4 * k, 's2')
        a.sw('zero', STATE + 4 * k, 's2')
    # the text list at level+4
    a.lbu('t0', 2, 's1')
    a.sll('t0', 't0', 2)
    a.addu('t0', 's1', 't0')
    a.addiu('t0', 't0', 16)                           # texts
    a.lbu('t1', 0, 's1')
    a.addiu('t2', 's2', TXT)
    a.label('ie_txt')
    a.beq('t1', 'zero', 'ie_txt_end')
    a.nop()
    a.lw('a0', 0, 't0')
    a.andi('t5', 'a0', 1)
    a.beq('t5', 'zero', 'ie_tab')
    a.addiu('v0', 'a0', -1)
    a.b('ie_put')
    a.nop()
    a.label('ie_tab')
    a.lui('t6', hi_lo(GLANG)[0])
    a.lw('t6', hi_lo(GLANG)[1], 't6')
    a.sll('t6', 't6', 2)
    a.addu('t6', 't6', 'a0')
    a.lw('v0', 0, 't6')
    a.label('ie_put')
    a.sw('v0', 0, 't2')
    a.addiu('t2', 't2', 4)
    a.addiu('t0', 't0', 4)
    a.b('ie_txt')
    a.addiu('t1', 't1', -1)
    a.label('ie_txt_end')
    a.sw('zero', 0, 't2')
    a.addiu('t2', 's2', TXT)
    a.sw('t2', 4, 's0')
    # table "avoid" objectives start completed. t0 = first row
    a.lbu('t1', 1, 's1')
    a.label('ie_av')
    a.beq('t1', 'zero', 'ie_out')
    a.lbu('t3', 0, 't0')
    a.addiu('t4', 'zero', AVOID)
    a.bne('t3', 't4', 'ie_av_next')
    a.nop()
    a.addiu('t3', 'zero', 1)
    a.sw('t3', OWN, 's2')
    a.lui('t3', 1)
    a.addu('t3', 's0', 't3')
    a.lw('a0', LV_PLAYER, 't3')
    a.lbu('a1', 2, 't0')
    a.addiu('sp', 'sp', -0x10)
    a.sw('t0', 0, 'sp')
    a.sw('t1', 4, 'sp')
    a.jal(OBJCOMPLETE)
    a.move('a2', 'zero')
    a.lw('t0', 0, 'sp')
    a.lw('t1', 4, 'sp')
    a.addiu('sp', 'sp', 0x10)
    a.sw('zero', OWN, 's2')
    a.label('ie_av_next')
    a.addiu('t0', 't0', 20)
    a.b('ie_av')
    a.addiu('t1', 't1', -1)
    a.label('ie_out')
    a.ld('ra', 0x30, 'sp')
    a.ld('s0', 0, 'sp')
    a.ld('s1', 0x10, 'sp')
    a.ld('s2', 0x20, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x40)

    # ---- briefing cards (after ShMenu5::buildStatus)
    a.label('m5')
    a.addiu('sp', 'sp', -0x40)
    a.sd('ra', 0x30, 'sp')
    a.sd('s0', 0, 'sp')
    a.sd('s1', 0x8, 'sp')
    a.sd('s2', 0x10, 'sp')
    a.sd('s3', 0x18, 'sp')
    a.sd('s4', 0x20, 'sp')
    a.jal(M5_BUILD)
    a.move('s0', 'a0')
    a.addiu('s1', 'zero', 1)
    a.label('m5_lv')
    a.sll('t0', 's1', 2)
    a.li('t1', DATA + LVTAB)
    a.addu('t1', 't1', 't0')
    a.lw('s2', 0, 't1')                               # record
    a.beq('s2', 'zero', 'm5_next')
    a.addu('t1', 's0', 't0')
    a.lw('s3', M5_CARDS, 't1')                        # card
    a.beq('s3', 'zero', 'm5_next')
    a.lbu('t0', 0, 's2')
    a.sw('t0', CARD_N, 's3')
    a.lbu('t1', 2, 's2')
    a.sll('t1', 't1', 2)
    a.addu('s2', 's2', 't1')
    a.addiu('s2', 's2', 16)                           # texts
    a.move('s4', 'zero')
    a.label('m5_txt')
    a.slt('t1', 's4', 't0')
    a.beq('t1', 'zero', 'm5_next')
    a.nop()
    a.jal('resolve')
    a.lw('a0', 0, 's2')
    a.move('a1', 'v0')
    # a0 = card + CARD_TXT + s4 * 0x64
    a.sll('t3', 's4', 6)
    a.sll('t4', 's4', 5)
    a.addu('t3', 't3', 't4')
    a.sll('t4', 's4', 2)
    a.addu('t3', 't3', 't4')
    a.addu('a0', 's3', 't3')
    a.jal(STRCPY)
    a.addiu('a0', 'a0', CARD_TXT)
    a.addiu('s2', 's2', 4)
    a.addiu('s4', 's4', 1)
    a.b('m5_txt')
    a.lw('t0', CARD_N, 's3')
    a.label('m5_next')
    a.addiu('s1', 's1', 1)
    a.sltiu('t0', 's1', 15)
    a.bne('t0', 'zero', 'm5_lv')
    a.nop()
    a.ld('ra', 0x30, 'sp')
    a.ld('s0', 0, 'sp')
    a.ld('s1', 0x8, 'sp')
    a.ld('s2', 0x10, 'sp')
    a.ld('s3', 0x18, 'sp')
    a.ld('s4', 0x20, 'sp')
    a.jr('ra')
    a.addiu('sp', 'sp', 0x40)
    code = a.assemble()
    assert len(code) <= CODE_SIZE, f'objectives code too big: {len(code)} of {CODE_SIZE}'
    return code, dict(a.labels)


ORIG_COUNT = {0: 0, 1: 7, 7: 7, 9: 5, 11: 6}


def _count_func(va, reg, counts):
    a = Asm(va)
    t = va + 32
    a.sltiu('v0', reg, 15)
    a.beq('v0', 'zero', 'zero')
    a.lui('v1', hi_lo(t)[0])
    a.addu('v1', 'v1', reg)
    a.jr('ra')
    a.lbu('v0', hi_lo(t)[1], 'v1')
    a.label('zero')
    a.jr('ra')
    a.move('v0', 'zero')
    a.raw(bytes(counts) + bytes(1))
    code = a.assemble()
    assert len(code) <= COUNT_SIZE
    return code


def _data(levels, orig_ie0=None, orig_oc0=None):
    """The DATA cave: runtime area, class function tables, one record per customized level,
    then the own texts."""
    d = bytearray(DATA_SIZE)
    for lid in range(15):
        vt, oc, ie = CLASSES.get(lid, (None, orig_oc0 or 0, orig_ie0 or 0))
        struct.pack_into('<I', d, ORIG_OC + 4 * lid, oc)
        struct.pack_into('<I', d, ORIG_IE + 4 * lid, ie)
    pos = RECS
    strings = []                                       # (offset of the text word, text)
    for code, rows in levels.items():
        lid = LEVEL_CODES.index(code)
        R = _records(code, rows, None)
        rec = bytearray([R['n'], len(R['table']), len(R['supp']), 0]) + bytes(R['map']) + bytes(2)
        for lo, hi in R['supp']:
            rec += struct.pack('<HH', lo, hi)
        tw = len(rec)
        for kind, v in R['texts']:
            if kind == 'tab':
                rec += struct.pack('<I', v)
            else:
                strings.append((pos + len(rec), v))
                rec += bytes(4)
        for slot, (kind, need, lo, hi, flo, fhi, word, left) in R['table']:
            if isinstance(word, str):
                strings.append((pos + len(rec) + 12, word))
                word = 0
            rec += struct.pack('<BBBBHHHHII', kind, need, slot, 0, lo, hi, flo, fhi, word, left)
        del tw
        if pos + len(rec) > DATA_SIZE:
            raise ValueError('Too many objectives changed for the space the program has: use fewer levels or fewer objectives from other levels.')
        d[pos:pos + len(rec)] = rec
        struct.pack_into('<I', d, LVTAB + 4 * lid, DATA + pos)
        pos += len(rec)
        pos += -pos % 4
    for off, text in strings:
        e = text.encode('latin1', 'replace')[:99] + b'\0'
        if pos + len(e) > DATA_SIZE:
            raise ValueError('Not enough room for your objective texts: make them shorter.')
        d[pos:pos + len(e)] = e
        struct.pack_into('<I', d, off, (DATA + pos) | 1)
        pos += len(e)
        pos += -pos % 4
    return bytes(d), pos


def used_bytes(levels):
    """How much of the data space a set of level lists takes (for the Level tab)."""
    return _data({c: normalize(c, r) for c, r in levels.items()})[1]


def patch(elf, orig, levels, newslot_labels=None):
    """levels: {code: rows} as saved by the Level tab (defaults are skipped). Returns the
    patched program; the program unchanged when no level has its own list."""
    levels = {c: normalize(c, r) for c, r in (levels or {}).items() if c in LEVEL_CODES}
    levels = {c: r for c, r in levels.items() if c == 'TEST' or not is_default(c, r)}
    if 'TEST' in levels and not newslot_labels:
        del levels['TEST']
    if not levels:
        return elf
    for va, words in ((OBJCOMPLETE, OC_ORIG), (OBJFAILED, OF_ORIG)):
        assert (_w(orig, va), _w(orig, va + 4)) == words, f'unexpected program at {va:#x}'
    assert _w(orig, M5_CALL) == 0x0C000000 | (M5_BUILD >> 2)
    for lid, (vt, oc, ie) in CLASSES.items():
        assert _w(orig, vt + VT_OC) == oc and _w(orig, vt + VT_IE) == ie, f'unexpected vtable {vt:#x}'
    code, L = _build()
    ns = newslot_labels or {}
    data, _used = _data(levels, CLASSES[4][2], ns.get('objc'))
    b = bytearray(elf)
    o = hitpoints.v2o(b, CODE)
    b[o:o + CODE_SIZE] = code + orig[o + len(code):o + CODE_SIZE]
    o = hitpoints.v2o(b, DATA)
    b[o:o + DATA_SIZE] = data
    J = lambda t: 0x08000000 | (t >> 2)          # noqa: E731
    _put(b, OBJCOMPLETE, J(L['g_oc']))
    _put(b, OBJCOMPLETE + 4, 0)
    _put(b, OBJFAILED, J(L['g_of']))
    _put(b, OBJFAILED + 4, 0)
    for code_, rows in levels.items():
        lid = LEVEL_CODES.index(code_)
        vt = CLASSES[lid][0] if lid else ns['vt']
        _put(b, vt + VT_OC, L['oc'])
        _put(b, vt + VT_IE, L['ie'])
    counts = [len(levels[c]) if c in levels else ORIG_COUNT.get(i, 4) for i, c in enumerate(LEVEL_CODES)]
    for va, reg in COUNT_FUNCS:
        f = _count_func(va, reg, counts)
        o = hitpoints.v2o(b, va)
        b[o:o + COUNT_SIZE] = f + bytes(COUNT_SIZE - len(f))
    _put(b, M5_CALL, 0x0C000000 | (L['m5'] >> 2))
    return bytes(b)
