"""The upgrade shown when a mission is completed (ShReviewLevelState::drawUpgrade): its
caption and its picture, per level. (research/levelstart.md section 3.)

The caption is the level's 5-pointer string table (one per language; the game points all
five at one English string). All captions sit in one string pool (0x42e6a0..0x42e7af) only
these tables use: the patch keeps "UPGRADE :" and repacks the captions (new or the game's)
into the rest of the pool and repoints every table. Level 0 (the custom levels) shows
"NONE" (0x437030, edited in place).

The picture is a texture the review screen finds by name in the level's own XX.PCK. A new
picture is a texture named 'upgrade.rgba' added to that archive (a copy of a 64x64 8-bit
texture of the level, re-encoded with the user's image); the level's picture case then
loads 'upgrade.rgba' (its lui/addiu pair repointed to that name, put at the end of the pool).
The screen changes nothing in the game: the next level's weapons come from its own
loadout (the Weapons tab)."""
import re
import struct

from . import hitpoints, texture, vk, vkstream

POOL, POOL_END = 0x42e6a0, 0x42e7b0
UPGRADE_LABEL_ROOM = 16                     # "UPGRADE :" keeps its place
NONE_STR, NONE_ROOM = 0x437030, 16           # level 0's caption, edited in place
PIC_NAME = 'upgrade.rgba'
MAX_LEN = 35                                 # about what fits on the screen

# level -> (table, game's caption, picture case lui, addiu, game's picture)
LEVELS = {
    'PG1': (0x37bbb8, 'UNGUIDED MISSILE', 0x1b2364, 0x1b2368, 'weapon_ammo_unguidedmissle.rgba'),
    'GE1': (0x37baf8, 'GUN CAPACITY X 2', 0x1b2358, 0x1b2360, 'weapon_ammo_9mm.rgba'),
    'VE1': (0x37bba0, 'GUIDED MISSILE', 0x1b234c, 0x1b2354, 'weapon_ammo_guidedmissle.rgba'),
    'KW1': (0x37bb88, 'SMOKE SCREEN', 0x1b2340, 0x1b2348, 'weapon_ammo_smoke.rgba'),
    'FR1': (0x37bb70, '15 MM GUNS', 0x1b2334, 0x1b233c, 'weapon_ammo_15mm.rgba'),
    'PAN1': (0x37bae0, 'EMP CANNON', 0x1b2328, 0x1b2330, 'weapon_ammo_emp.rgba'),
    'PG2': (0x37bb58, 'MISSILE CAPACITY X 2', 0x1b231c, 0x1b2324, 'weapon_ammo_guidedmissle.rgba'),
    'EN2': (0x37ba80, 'FLAME THROWER', 0x1b2310, 0x1b2318, 'weapon_ammo_mine.rgba'),
    'GE2': (0x37bb28, '25MM GUNS', 0x1b2304, 0x1b230c, '2p_weapon_ammo_25mm.rgba'),
    'PAN2': (0x37bb10, 'SWARM MISSILES', 0x1b22f8, 0x1b2300, 'weapon_ammo_swarmmissle.rgba'),
    'FR2': (0x37ba98, 'GUIDED EMP CANNON', 0x1b22ec, 0x1b22f4, 'weapon_ammo_emp.rgba'),
    'KW2': (0x37bab0, 'RAIL GUN', 0x1b22e0, 0x1b22e8, 'weapon_ammo_nrg.rgba'),
    'VE2': (0x37bac8, 'TURBO RECHARGE X 2', 0x1b22d4, 0x1b22dc, 'speed_back_arrow.rgba'),
    'TEST': (None, 'NONE', 0x1b2388, 0x1b2390, 'weapon_ammo_9mm.rgba'),
}
ORDER = ['PG1', 'GE1', 'VE1', 'KW1', 'FR1', 'PAN1', 'PG2', 'EN2', 'GE2', 'PAN2', 'FR2', 'KW2', 'VE2']


def _word(b, va):
    return struct.unpack_from('<I', b, hitpoints.v2o(b, va))[0]


def _put(b, va, w):
    struct.pack_into('<I', b, hitpoints.v2o(b, va), w & 0xffffffff)


def clean(text):
    t = re.sub(r'\s+', ' ', str(text or '')).strip().upper()
    return t.encode('latin1', 'replace').decode('latin1')[:MAX_LEN]


def check(orig):
    for c, (tab, cap, lui, addiu, _pic) in LEVELS.items():
        if tab is not None:
            p = _word(orig, tab)
            o = hitpoints.v2o(orig, p)
            if orig[o:orig.index(b'\0', o)].decode('latin1') != cap:
                raise ValueError(f'upgrade: unexpected caption for {c}')
        if _word(orig, lui) >> 16 != 0x3c04:       # lui a0,...
            raise ValueError(f'upgrade: unexpected picture case for {c}')


def patch(elf, orig, texts, pictures):
    """texts {code: caption}, pictures {codes whose XX.PCK holds upgrade.rgba}."""
    texts = {c: clean(t) for c, t in (texts or {}).items() if c in LEVELS and clean(t)}
    pictures = {c for c in (pictures or ()) if c in LEVELS}
    if not texts and not pictures:
        return elf
    check(orig)
    b = bytearray(elf)
    # the pool: "UPGRADE :" stays, then every level's caption, then the picture name
    o0 = hitpoints.v2o(b, POOL)
    pool = bytearray(orig[o0:o0 + UPGRADE_LABEL_ROOM])
    at = {}
    for c in ORDER:
        s = (texts.get(c) or LEVELS[c][1]).encode('latin1') + b'\0'
        at[c] = POOL + len(pool)
        pool += s
    pic_at = None
    if pictures:
        pic_at = POOL + len(pool)
        pool += PIC_NAME.encode() + b'\0'
    if POOL + len(pool) > POOL_END:
        raise ValueError(f'The upgrade captions are {POOL + len(pool) - POOL_END} characters too long in total (shorten some)')
    pool += bytes(POOL_END - POOL - len(pool))
    b[o0:o0 + len(pool)] = pool
    for c in ORDER:
        tab = LEVELS[c][0]
        for k in range(5):
            _put(b, tab + 4 * k, at[c])
    if 'TEST' in texts:
        s = texts['TEST'].encode('latin1')[:NONE_ROOM - 1]
        o = hitpoints.v2o(b, NONE_STR)
        b[o:o + NONE_ROOM] = s + bytes(NONE_ROOM - len(s))
    if pic_at is not None:
        hi = (pic_at + 0x8000) >> 16
        lo = pic_at & 0xffff
        for c in pictures:
            lui, addiu = LEVELS[c][2], LEVELS[c][3]
            _put(b, lui, (_word(orig, lui) & 0xffff0000) | hi)
            _put(b, addiu, (_word(orig, addiu) & 0xffff0000) | lo)
    return bytes(b)


# ---------------------------------------------------------------- the picture texture
def _textures_any(d):
    """Every vkDMATexture of an archive, also those vk.objects does not name (a plug-in
    list in their header): [(Texture, object)]"""
    import bisect
    mag = [m.start() for m in re.finditer(re.escape(vk.MAGIC), d)]
    out = []
    for m in re.finditer(rb'vkDMATexture\x00[\x00-\xff]\x00\x00\x03\x00\x00\x00\x00', d):
        p = m.end()
        ln = struct.unpack_from('<I', d, p)[0]
        if not 0 < ln < 200:
            continue
        ob = vk.Obj()
        ob.name = d[p + 4:p + 3 + ln].decode('latin1', 'replace')
        ob.cls, ob.data_off, ob.start = 'vkDMATexture', p + 4 + ln, m.start()
        k = bisect.bisect_right(mag, m.start())
        ob.end = mag[k] if k < len(mag) else len(d)
        try:
            out.append((texture.parse(d, ob), ob))
        except (ValueError, struct.error):
            pass
    return out


def find_texture(d, name):
    base = name.lower()
    for t, ob in _textures_any(d):
        if t.name.replace('\\', '/').split('/')[-1].lower() == base:
            return t
    return None


def set_picture(d, img):
    """The level archive with 'upgrade.rgba' holding img (added once, as a copy of one of
    the level's 64x64 8-bit textures)."""
    t = find_texture(d, PIC_NAME)
    if t is None:
        pcs, tail = vkstream.split(d)
        ok = [tt.name for tt, _ob in _textures_any(d) if (tt.w, tt.h, tt.psm, tt.nlevels) == (64, 64, 0x13, 1)]
        ok.sort(key=lambda n: 'weapon_ammo' not in n)
        names = {pp.name: i for i, pp in enumerate(pcs) if pp.cls == 'vkDMATexture' and pp.data_off}
        src = next((names[n] for n in ok if n in names), None)
        if src is None:
            raise ValueError('This level has no 64 x 64 texture to start the picture from')
        p = pcs[src]
        body = p.body
        old = p.name.encode('latin1') + b'\0'
        k = body.index(struct.pack('<I', len(old)) + old)
        new = PIC_NAME.encode() + b'\0'
        body = body[:k] + struct.pack('<I', len(new)) + new + body[k + 4 + len(old):]
        q = vkstream.Piece()
        q.cls, q.name, q.body = p.cls, PIC_NAME, body
        q.data_off = (p.data_off + len(new) - len(old)) if p.data_off else None
        q.path = (p.path or '').replace(chr(92), '/').rsplit('/', 1)[0] + '/' + PIC_NAME if p.path else PIC_NAME
        # the inserted piece's path is the trailer of the piece before it: put it after src
        pcs.insert(src + 1, q)
        d = vkstream.join(pcs, tail)
        t = find_texture(d, PIC_NAME)
    return texture.apply_patches(d, texture.encode(d, t, img))
