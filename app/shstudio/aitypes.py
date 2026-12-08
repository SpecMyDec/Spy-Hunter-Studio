"""Using an AI type in a level that does not ship it (e.g. Road_Lord in Proving Grounds).

An AI block's Type is a record in the program's vehicle table (see hitpoints.py):
name, model file and model folder. The level's XXD.PCK must contain that model,
or the game cannot build the vehicle. Every type's objects sit in its folder and
share the model's stem:  <stem>.vk, <stem>_pieces.vk (destroyed parts),
<stem>_wheels.vk, <stem>_wheels_blur.vk and <stem>.vkanim. They keep their global
source paths (vehicles/enemies/... etc.), so they can be copied as they are; their
textures come from the source level's XX.PCK.
"""
import re
import struct

from . import hitpoints, models, vk, vkstream


def bot_types(elf):
    """{type name: {'model', 'folder'}} from the program's vehicle table."""
    out = {}
    for k in range(hitpoints.BOT_COUNT):
        o = hitpoints.v2o(elf, hitpoints.BOT_TABLE + k * hitpoints.BOT_SIZE)
        name = hitpoints._cstr(elf, struct.unpack_from('<I', elf, o + 0x20)[0])
        model = hitpoints._cstr(elf, struct.unpack_from('<I', elf, o + 0x24)[0])
        folder = hitpoints._cstr(elf, struct.unpack_from('<I', elf, o + 0x28)[0])
        if name:
            out[name] = {'model': model, 'folder': folder}
    return out


def _stem(model):
    return model[:-3] if model.lower().endswith('.vk') else model


NAMES = re.compile(rb'([A-Za-z0-9_./\\-]{3,})\x00')   # NUL-terminated names in an object


def type_pieces(d, model, extra=()):
    """Indices of the archive's objects that belong to a type with this model: its model,
    the models named <stem>_... (pieces, wheels, ...), its animations <stem>.vkanim,
    <stem>_*.vkanim, <stem><digit>.vkanim (the Enforcer's guns and driver, the soldiers'
    clips, ...), plus any of `extra` (file names, e.g. the weapons it drops)."""
    stem = _stem(model).lower()
    extra = {e.lower() for e in extra}
    pcs, _ = vkstream.split(d)
    out = []
    for i, p in enumerate(pcs):
        base = (p.path or '').replace(chr(92), '/').split('/')[-1].lower()
        if p.cls == 'vkModel':
            ok = base == stem + '.vk' or (base.startswith(stem + '_') and not base.endswith('_ext.vk'))
        elif p.cls == 'vkJointAnimation':
            rest = base[len(stem):] if base.startswith(stem) else None
            ok = rest is not None and rest.endswith('.vkanim') and (rest[:1] in ('_', '.') or rest[:1].isdigit())
        else:
            continue
        if not ok and extra:
            # an extra model (a dropped weapon) brings its animations and pieces too: the
            # water mine's water_mine.vkanim, without which the level crashes on load
            for e in extra:
                es = _stem(e)
                if p.cls == 'vkJointAnimation' and base.startswith(es):
                    r = base[len(es):]
                    ok = r.endswith('.vkanim') and (r[:1] in ('_', '.') or r[:1].isdigit())
                elif p.cls == 'vkModel':
                    ok = base == es + '_pieces.vk'
                if ok:
                    break
        if ok or base in extra:
            out.append(i)
    return out


# vehicles the program lists but whose model is on no level of the disc (cut content):
# the game builds them without a model and crashes while loading the level
NOT_ON_DISC = {'NPC_Ramp_Truck', 'NPC_Crane', 'NPC_Hummer', 'NPC_Pol_Polizei', 'NPC_Pickup_Truck', 'NPC_Gondola',
               'NPC_L_Cargo_Ship', 'NPC_S_Cargo_Ship', 'NPC_Oil_Tanker', 'NPC_Tug_Boat', 'NPC_Shrimp_Boat',
               'NPC_Cigarette_Boat', 'Stealth_Car', 'Smoke_Stack', 'M_Launcher', 'Enemy_White_Rabbit'}

# TARGET.TXT types whose model is in no archive on the disc (cut content)
TARGET_NO_MODEL = {'Green_Bouy', 'Nostra_Ship', 'Red_Bouy', 'Target_LPMan', 'Target_Mid_Laser', 'Target_Pickup',
                   'Target_Red_Boat', 'Target_defense_crane'}

# types whose model only loads in their own level (none known since the importer copies
# every texture and texture sequence a model names): {type: level code}
HOME_ONLY = {}


def blocked(code):
    """Types that cannot be used in this level (cut from the disc, or home-level only)."""
    return NOT_ON_DISC | {t for t, home in HOME_ONLY.items() if home != code}


# vehicles whose body has its wheels modelled in but that ship with no <stem>_wheels.vk /
# _wheels_blur.vk: as a bot the game looks those up, fails, tries to read them from the
# disc and hangs on the load. They get invisible stand-ins (stand_in_wheels).
NEEDS_STANDIN_WHEELS = {'ies_convoy_truck.vk', 'radar_truck.vk'}


def stand_in_wheels(d, model_path):
    """Add invisible <stem>_wheels.vk and <stem>_wheels_blur.vk for the model at model_path
    (cloned from the weapons van's, which every level has, with every wheel node shrunk
    to nothing), right before the model. -> new D.PCK bytes (unchanged if not needed)"""
    import numpy as np
    pcs, tail = vkstream.split(d)

    def base(p):
        return (p.path or '').replace(chr(92), '/').split('/')[-1]
    folder, name = model_path.rsplit('/', 1)
    stem = name[:-3]
    have = {base(p).lower() for p in pcs}
    at = next((i for i, p in enumerate(pcs) if (p.path or '') == model_path), None)
    if at is None:
        return d
    ms = models.models_in(d)
    for suffix in ('_wheels.vk', '_wheels_blur.vk'):
        new = stem + suffix
        if new.lower() in have:
            continue
        donor = next((p for p in pcs if base(p).lower() == 'weapons_van' + suffix), None)
        if donor is None:
            donor = next((p for p in pcs if base(p).lower().endswith(suffix)), None)
        if donor is None:
            raise KeyError(f'no wheels model in the level to stand in for {new}')
        body = bytearray(donor.body)
        r = models.read_model(d, ms[base(donor)]) if base(donor) in ms else None
        for nd in (r['nodes'] if r else []):
            L = np.asarray(nd['local'], np.float32)
            old = struct.pack('<16f', *L.ravel())
            if not nd['name'] or body.count(old) != 1:
                continue
            S = L.copy()
            S[:3, :3] *= 1e-4                # the wheel shrinks to a point where it was
            o = body.find(old)
            body[o:o + 64] = struct.pack('<16f', *S.ravel())
        q = vkstream.Piece()
        q.cls, q.name, q.data_off = donor.cls, donor.name, donor.data_off
        # the object's own name: u32 length + name + NUL, early in its header
        ob, nb = (base(donor) + chr(0)).encode('latin1'), (new + chr(0)).encode('latin1')
        k = body.find(ob, 0, 200)
        if k < 4 or struct.unpack_from('<I', body, k - 4)[0] != len(ob):
            raise ValueError(f'cannot rename {base(donor)}')
        body[k - 4:k + len(ob)] = struct.pack('<I', len(nb)) + nb
        q.body = bytes(body)
        q.path = folder + '/' + new
        pcs.insert(at, q)
        at += 1
        have.add(new.lower())
    return vkstream.join(pcs, tail)


def weapon_models(elf):
    """Model files of the weapons in the program's weapon table (gWeaponParams: barrels,
    mines, bombs ...) - an enemy that drops them needs them in the level."""
    out = []
    try:
        base, size = None, 0
        shoff = struct.unpack_from('<I', elf, 0x20)[0]
        shn, shstr = struct.unpack_from('<HH', elf, 0x30)
        secs = [struct.unpack_from('<10I', elf, shoff + 40 * i) for i in range(shn)]
        so = secs[shstr][4]
        nm = lambda o, b: elf[b + o:elf.index(b'\0', b + o)].decode('latin1')
        by = {nm(x[0], so): x for x in secs}
        sym, strt = by['.symtab'], by['.strtab']
        for k in range(sym[5] // 16):
            n, val, sz, info, _o, _sh = struct.unpack_from('<IIIBBH', elf, sym[4] + 16 * k)
            if nm(n, strt[4]) == 'gWeaponParams':
                base, size = val, sz
                break
        if base is None:
            return out
        o0 = hitpoints.v2o(elf, base)
        for w in struct.unpack_from(f'<{size // 4}I', elf, o0):
            try:
                t = hitpoints._cstr(elf, w)
            except Exception:      # noqa: BLE001
                continue
            if t and t.lower().endswith('.vk') and t not in out:
                out.append(t)
    except Exception:      # noqa: BLE001
        pass
    return out


class MissingSequence(KeyError):
    """The source level holds a texture sequence the type needs inside another object."""


def has_type(d, model):
    return model in models.models_in(d)


def import_type(dst_d, dst_t, src_d, src_t, model, extra=()):
    """Copy a type's objects (and the textures they use) from one level into another.
    Only what the level lacks is copied, so a type copied in by an older version that
    missed a dependency gets it on the next save. Returns (new D.PCK, new XX.PCK,
    [copied object names])."""
    sp, _ = vkstream.split(src_d)
    idx = type_pieces(src_d, model, extra)
    if not idx:
        raise KeyError(f'{model} is not in the source level')

    def base_of(p):
        return (p.path or '').replace(chr(92), '/').split('/')[-1].lower()
    # models the type's models name (the 18-wheeler's debris model boat_piece.vk, ...):
    # copy those the level lacks too, or the game fails looking them up while loading
    sms = models.models_in(src_d)
    have = {base_of(p) for p in vkstream.split(dst_d)[0] if p.cls in ('vkModel', 'vkJointAnimation')}
    have |= {n.lower() for n in models.models_in(dst_d)}
    by_base = {}
    for i, p in enumerate(sp):
        if p.cls in ('vkModel', 'vkJointAnimation'):
            by_base.setdefault(base_of(p), i)
    idx = set(idx)
    todo = list(idx)
    while todo:
        i = todo.pop()
        for m in re.finditer(rb'([A-Za-z0-9_./\\-]+\.vk(?:anim)?)\x00', sp[i].body):
            base = m.group(1).decode('latin1').replace(chr(92), '/').split('/')[-1].lower()
            j = by_base.get(base)
            if j is None or j in idx or base.endswith('_ext.vk'):
                continue
            idx.add(j)
            todo.append(j)
    family = {base_of(sp[i]) for i in idx}         # the type's objects and everything they name
    family_idx = set(idx)
    idx = {i for i in idx if base_of(sp[i]) not in have}
    if not idx:
        # all its objects are there already (copied by an older version): still add the
        # textures they name that the level lacks (1.21.1 and older missed some)
        fam = [sp[i] for i in sorted(family_idx)]
        strings = set()
        for p in fam:
            strings |= {m.group(1).decode('latin1') for m in NAMES.finditer(p.body)}
        try:
            return dst_d, _copy_textures(dst_t, src_t, _texture_names(fam, src_d, src_t, strings, sms)), []
        except KeyError:        # a texture this source does not have: leave the level as it is
            return dst_d, dst_t, []
    # texture sequences the copied objects name (the water mine's mine_bolt.vkts; each
    # holds its own frames) that the level lacks: the game crashes looking them up
    dst_seq = {(p.name or '').lower() for p in vkstream.split(dst_d)[0] if p.cls == 'vkTextureSequence'}
    src_seq = {(p.name or '').lower(): i for i, p in enumerate(sp) if p.cls == 'vkTextureSequence'}
    strings = set()
    for i in idx:
        strings |= {m.group(1).decode('latin1') for m in NAMES.finditer(sp[i].body)}
    seqs = {src_seq[k.lower()] for k in strings if k.lower() in src_seq and k.lower() not in dst_seq}
    # a sequence the source holds only inside another object (KW2 keeps mine_bolt.vkts in
    # nostra_generator.vk) cannot be copied: the level would crash loading the water mine,
    # so this source will not do (the caller tries the next level with the type)
    # (a sequence held inside one of the copied objects themselves comes along with it:
    # IES_chopper_gate.vk carries its own stealth_gate.vkts)
    inside = set()
    for i in idx:
        inside |= seq_defined(sp[i].body)
    lost = sorted(k for k in strings if k.lower().endswith('.vkts') and k.lower() not in src_seq
                  and k.lower() not in dst_seq and k.lower() not in inside)
    if lost:
        raise MissingSequence(f'{model}: texture sequence {lost[0]} cannot be copied from this level')
    for i in seqs:          # a sequence names its frames: textures in XX.PCK (mine_bolt01.rgba ...)
        strings |= {m.group(1).decode('latin1') for m in NAMES.finditer(sp[i].body)}
    idx |= seqs
    copied = [sp[i] for i in sorted(idx)]          # the source level's order: dependencies first
    texnames = _texture_names(copied, src_d, src_t, strings, sms)
    # objects go in front of the first prop list (with the other models), and in front of
    # any of the family already there: a model has to come after the models it names
    dp, tail = vkstream.split(dst_d)
    ext_starts = {o.start for n, o in models.models_in(dst_d).items() if n.lower().endswith('_ext.vk')}
    at = next((i for i, o in enumerate(vk.objects(dst_d)) if o.start in ext_starts), len(dp))
    # models the level already has that NAME a copied piece must come after it, and the
    # ones a copied piece names (its debris, e.g. PAN2's own boat_piece.vk for the 18-wheeler)
    # must come before it: inserting in front of those crashed the level on load
    names_copied = {base_of(p) for p in copied}
    named_by_copied = set()
    for p in copied:
        named_by_copied |= {m.group(1).decode('latin1').replace(chr(92), '/').split('/')[-1].lower()
                            for m in re.finditer(rb'([A-Za-z0-9_./\\-]+\.vk(?:anim)?)\x00', p.body)}
    named_by_copied -= names_copied
    dependents = [i for i, p in enumerate(dp) if p.cls in ('vkModel', 'vkJointAnimation')
                  and base_of(p) not in named_by_copied
                  and any(n.encode('latin1') + b'\0' in p.body for n in names_copied)]
    deps = [i for i, p in enumerate(dp) if p.cls in ('vkModel', 'vkJointAnimation') and base_of(p) in named_by_copied]
    at = min([at] + dependents)
    if deps and max(deps) >= at:
        at = max(deps) + 1
        if dependents and min(dependents) < at:
            raise ValueError(f'{model}: cannot order it among the models it names and those naming it')
    for k, p in enumerate(copied):
        q = vkstream.Piece()
        q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path, p.data_off
        dp.insert(at + k, q)
    new_d = vkstream.join(dp, tail)
    for p in copied:
        if (p.path or '').replace(chr(92), '/').split('/')[-1].lower() in NEEDS_STANDIN_WHEELS:
            new_d = stand_in_wheels(new_d, p.path)
    return new_d, _copy_textures(dst_t, src_t, texnames), [(p.path or '').split('/')[-1] for p in copied]


def _texture_names(pieces, src_d, src_t, strings, sms):
    """The textures copied objects use, as they name them."""
    # textures used by the copied models (by their exact names, as the models name them)
    texnames = []
    for p in pieces:
        if p.cls != 'vkModel':
            continue
        nm = (p.path or '').replace(chr(92), '/').split('/')[-1]
        ob = sms.get(nm)
        if ob is None:
            continue
        r = models.read_model(src_d, ob)
        for part in (r['parts'] if r else []):
            if part['tex'] and part['tex'] not in texnames:
                texnames.append(part['tex'])
    # and every other texture they name (a second texture of a part the reader skips,
    # such as the Mid_Tower's gun_side.rgb): missing ones crash the game's shader loader
    # A model may name a texture by another path than the archive stores it under:
    # IES_chopper_turbo.vk names '../../../vehicles/civilians/IES_chopper.rgb', and the
    # archive has 'IES_chopper.rgb'. The game matches them by file name, so match those too
    # (the copy below finds the source texture by file name).
    src_tex = {p.name for p in vkstream.split(src_t)[0] if p.cls == 'vkDMATexture'}
    src_base = {n.replace(chr(92), '/').split('/')[-1].lower() for n in src_tex}
    for t in sorted(strings):
        if t in texnames:
            continue
        if t in src_tex or (re.search(r'\.rgba?$', t, re.I) and t.replace(chr(92), '/').split('/')[-1].lower() in src_base):
            texnames.append(t)
    return texnames


def _copy_textures(dst_t, src_t, texnames):
    """XX.PCK with the source textures named in texnames that it lacks added."""
    # into XX.PCK after the last texture (where model textures live)
    tp, ttail = vkstream.split(dst_t)
    have = {p.name for p in tp if p.cls == 'vkDMATexture'}
    srcp = {p.name: p for p in vkstream.split(src_t)[0] if p.cls == 'vkDMATexture'}
    have_base = {n.replace(chr(92), '/').split('/')[-1].lower() for n in have}   # the game matches by file name
    last = max(i for i, p in enumerate(tp) if p.cls == 'vkDMATexture')
    taken = set()           # source textures already copied: a model may name one texture two
    for t in texnames:      # ways (weapon_mine.rgb / ../weapons/textures/weapon_mine.rgb), and a
        if t in have:       # texture twice in an archive stops the level loading
            continue
        p = srcp.get(t)
        if p is None:       # named differently in the source archive: match by file name
            key = t.replace(chr(92), '/').split('/')[-1].lower()
            p = next((x for n, x in srcp.items() if n.replace(chr(92), '/').split('/')[-1].lower() == key), None)
        if p is None:
            raise KeyError(f'texture {t} not found in the source level')
        if p.name in have or id(p) in taken or p.name.replace(chr(92), '/').split('/')[-1].lower() in have_base:
            continue
        taken.add(id(p))
        q = vkstream.Piece()
        q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path, p.data_off
        last += 1
        tp.insert(last, q)
        have.add(p.name)
        have_base.add(p.name.replace(chr(92), '/').split('/')[-1].lower())
    if not taken:
        return dst_t            # nothing added: the same archive (callers check 'is not')
    return vkstream.join(tp, ttail)


def fix_order(d, shipped_d):
    """Copied models (pieces the shipped archive lacks) that come before a model they name
    are moved to just after it (the game looks names up while reading, so a model read
    before its debris / pieces crashes the load; 1.11 and older put an 18-wheeler copied
    into Panama 2 in front of PAN2's own boat_piece.vk). -> (new bytes, [moved names])"""
    pcs, tail = vkstream.split(d)
    shipped = {(p.cls, p.path) for p in vkstream.split(shipped_d)[0]}

    def base(p):
        return (p.path or '').replace(chr(92), '/').split('/')[-1].lower()
    moved = []
    for _ in range(len(pcs)):
        pos = {base(p): i for i, p in enumerate(pcs) if p.cls in ('vkModel', 'vkJointAnimation')}
        hit = None
        for i, p in enumerate(pcs):
            if p.cls != 'vkModel' or (p.cls, p.path) in shipped:
                continue
            names = {m.group(1).decode('latin1').replace(chr(92), '/').split('/')[-1].lower()
                     for m in re.finditer(rb'([A-Za-z0-9_./\\-]+\.vk(?:anim)?)\x00', p.body)} - {base(p)}
            later = [pos[n] for n in names if n in pos and pos[n] > i]
            if later:
                hit = (i, max(later))
                break
        if hit is None:
            break
        i, j = hit
        p = pcs.pop(i)
        pcs.insert(j, p)                  # (j shifted down by one: lands just after it)
        moved.append(base(p))
    if not moved:
        return d, []
    return vkstream.join(pcs, tail), moved


_SEQ_DEF = re.compile(rb'vkTextureSequence\x00.\x00\x00\x03\x00\x00\x00\x00(....)', re.S)


def seq_defined(body):
    """Names (lower case) of texture sequences DEFINED inside an object (a zero u32 after the
    class tag, then the name and its frames), not just referenced by it."""
    out = set()
    for m in _SEQ_DEF.finditer(body):
        n = struct.unpack('<I', m.group(1))[0]
        if 0 < n < 200:
            out.add(body[m.end():m.end() + n - 1].decode('latin1', 'replace').lower())
    return out


def missing_sequences(d):
    """Texture sequences (.vkts) the archive's models name but the archive lacks."""
    pcs, _ = vkstream.split(d)
    have = {(p.name or '').lower() for p in pcs if p.cls == 'vkTextureSequence'}
    out = []
    for p in pcs:
        if p.cls != 'vkModel':
            continue
        own = seq_defined(p.body)                     # sequences the model holds itself
        for m in NAMES.finditer(p.body):
            n = m.group(1).decode('latin1')
            if n.lower().endswith('.vkts') and n.lower() not in have and n not in out and n.lower() not in own:
                out.append(n)
    return out


def add_sequences(dst_d, dst_t, src_d, src_t, names):
    """Copy texture sequences (by the name the models use) and their frame textures from
    a level that holds them as their own objects. Each goes in front of the first object
    naming it. -> (new D.PCK, new XX.PCK, [names copied])"""
    sp = vkstream.split(src_d)[0]
    src = {(p.name or '').lower(): p for p in sp if p.cls == 'vkTextureSequence'}
    dp, tail = vkstream.split(dst_d)
    tp, ttail = vkstream.split(dst_t)
    srct = {p.name: p for p in vkstream.split(src_t)[0] if p.cls == 'vkDMATexture'}
    have_t = {p.name for p in tp if p.cls == 'vkDMATexture'}
    last = max(i for i, p in enumerate(tp) if p.cls == 'vkDMATexture')
    done = []
    for n in names:
        p = src.get(n.lower())
        if p is None:
            continue
        key = n.encode('latin1') + bytes(1)
        at = next((i for i, x in enumerate(dp) if key in x.body), None)
        if at is None:
            continue
        q = vkstream.Piece()
        q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path, p.data_off
        dp.insert(at, q)
        for m in NAMES.finditer(p.body):              # its frames
            t = m.group(1).decode('latin1')
            if t in srct and t not in have_t:
                f = srct[t]
                r = vkstream.Piece()
                r.cls, r.name, r.body, r.path, r.data_off = f.cls, f.name, f.body, f.path, f.data_off
                last += 1
                tp.insert(last, r)
                have_t.add(t)
        done.append(n)
    if not done:
        return dst_d, dst_t, []
    return vkstream.join(dp, tail), vkstream.join(tp, ttail), done


PLAYER_DIR = '../rom/ps2/data/vehicles/civilians/'   # where ShInterceptor::load looks


def _renamed(piece, old_base, new_base, new_path):
    """A copy of a vkModel object under another name (its own name: u32 length + name,
    early in the header) and path."""
    body = bytearray(piece.body)
    ob, nb = (old_base + chr(0)).encode('latin1'), (new_base + chr(0)).encode('latin1')
    k = body.find(ob, 0, 200)
    if k < 4 or struct.unpack_from('<I', body, k - 4)[0] != len(ob):
        raise ValueError(f'cannot rename {old_base}')
    body[k - 4:k + len(ob)] = struct.pack('<I', len(nb)) + nb
    q = vkstream.Piece()
    q.cls, q.name, q.data_off = piece.cls, piece.name, piece.data_off
    q.body, q.path = bytes(body), new_path
    return q


def add_player_vehicle(d, model, names=('player.vk', 'player_wheels_blur.vk')):
    """The player's start vehicle (the disguise ShInterceptor::load hangs on the spy car):
    copies of the vehicle's model and wheels under names[0] / names[1], in the player
    folder, right after the originals (which the archive must already hold: import the
    type first). Wheels: <stem>_wheels.vk, else <stem>_wheels_blur.vk, else an invisible
    stand-in. Copies made for an earlier choice are replaced. -> new D.PCK bytes"""
    pcs, tail = vkstream.split(d)

    def base(p):
        return (p.path or '').replace(chr(92), '/').split('/')[-1]
    pcs = [p for p in pcs if base(p).lower() not in (names[0].lower(), names[1].lower())]
    stem = model[:-3] if model.lower().endswith('.vk') else model
    at = next((i for i, p in enumerate(pcs) if p.cls == 'vkModel' and base(p).lower() == model.lower()), None)
    if at is None:
        raise KeyError(f'{model} is not in the level')
    pcs.insert(at + 1, _renamed(pcs[at], base(pcs[at]), names[0], PLAYER_DIR + names[0]))
    w = next((i for suffix in ('_wheels.vk', '_wheels_blur.vk') for i, p in enumerate(pcs)
              if p.cls == 'vkModel' and base(p).lower() == (stem + suffix).lower()), None)
    if w is not None:
        pcs.insert(w + 1, _renamed(pcs[w], base(pcs[w]), names[1], PLAYER_DIR + names[1]))
        return vkstream.join(pcs, tail)
    # no wheels model: the weapons van's, shrunk to nothing (every level has it)
    d2 = vkstream.join(pcs, tail)
    van = next((p for p in pcs if base(p).lower() == 'weapons_van_wheels.vk'), None)
    if van is None:
        raise KeyError('no wheels model to stand in')
    pcs.insert(at + 2, _renamed(van, base(van), names[1], PLAYER_DIR + names[1]))
    d2 = vkstream.join(pcs, tail)
    return _shrink_nodes(d2, names[1])


def _shrink_nodes(d, model_name):
    """Every named node of a model scaled to nothing (an invisible stand-in)."""
    import numpy as np
    ms = models.models_in(d)
    ob = ms.get(model_name)
    if ob is None:
        return d
    r = models.read_model(d, ob)
    b = bytearray(d)
    seg = bytes(d[ob.start:ob.end])
    for nd in (r['nodes'] if r else []):
        L = np.asarray(nd['local'], np.float32)
        old = struct.pack('<16f', *L.ravel())
        if not nd['name'] or seg.count(old) != 1:
            continue
        S = L.copy()
        S[:3, :3] *= 1e-4
        o = ob.start + seg.find(old)
        b[o:o + 64] = struct.pack('<16f', *S.ravel())
    return bytes(b)
