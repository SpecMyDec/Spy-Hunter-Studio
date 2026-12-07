"""Estimate of the game memory a level uses (research/memory.md: measured with ~170 PCSX2
save states, heap walk of vkArena / vkFreeableArena).

At level load the game makes LevelArena of everything left (24,794,672 B on 32 MB) and
splits it: StaticLevelArena takes XX.PCK (+ water) and shrinks to what it used, the
DynamicLevelArena gets the rest for XXD.PCK, the bots and the objects. Archives are parsed
object by object (never kept whole), so the cost follows what is in them:

    static  = sum(texture body + 2090) + 1.08 x track body + other bodies + 1.42 MB if water
    dynamic = 3.7 MB + size(XXD.PCK) + 270 KB (first bot) + 9.5 KB x bots

Error about +-0.3 MB on the shipped levels. Large object lists and props are not counted."""
import os

from . import vkstream, water

BUDGET_32 = 24_794_672
BUDGET_128 = 24_794_672 + (0x07FE0000 - 0x01FE0000)      # the stack moved to 0x07FE0000
TEX_EXTRA = 2090
TRACK_FACTOR = 1.08
WATER = 1_420_000
DYN_BASE = 3_700_000
FIRST_BOT = 270_000
PER_BOT = 9_500
WARN, DANGER = 2_000_000, 1_200_000                      # free bytes: tight / likely to fail

_cache = {}


def _static_of(d):
    key = (len(d), hash(d[:65536]), hash(d[-65536:]))
    if key in _cache:
        return _cache[key]
    tex = track = other = 0
    for p in vkstream.split(d)[0]:
        n = len(p.body)
        if p.cls == 'vkDMATexture':
            tex += n + TEX_EXTRA
        elif p.cls == 'vkTrack':
            track += n
        else:
            other += n
    v = int(tex + TRACK_FACTOR * track + other)
    if len(_cache) > 64:
        _cache.clear()
    _cache[key] = v
    return v


def estimate(level_pck, d_pck, wtr, npc_rows, ram128=False):
    """level_pck / d_pck / wtr: bytes (wtr may be None); npc_rows: tables.parse_npc rows."""
    static = _static_of(level_pck)
    has_water = bool(wtr) and any(w['mask'].any() for w in water.parse(wtr))
    if has_water:
        static += WATER
    bots = sum(int(r.get('count') or 0) for r in (npc_rows or []))
    bots += 1                                            # the weapons van
    dyn = DYN_BASE + len(d_pck) + FIRST_BOT + PER_BOT * bots
    budget = BUDGET_128 if ram128 else BUDGET_32
    used = static + dyn
    free = budget - used
    state = 'ok' if free >= WARN else 'tight' if free >= DANGER else 'over'
    return {'static': static, 'dynamic': dyn, 'used': used, 'budget': budget, 'free': free, 'state': state,
            'bots': bots, 'water': has_water, 'ram128': bool(ram128)}
