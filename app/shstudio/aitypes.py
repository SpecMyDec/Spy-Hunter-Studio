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
    idx = {i for i in idx if base_of(sp[i]) not in have}
    if not idx:
        return dst_d, dst_t, []
    # texture sequences the copied objects name (the water mine's mine_bolt.vkts; each
    # holds its own frames) that the level lacks: the game crashes looking them up
    dst_seq = {(p.name or '').lower() for p in vkstream.split(dst_d)[0] if p.cls == 'vkTextureSequence'}
    src_seq = {(p.name or '').lower(): i for i, p in enumerate(sp) if p.cls == 'vkTextureSequence'}
    strings = set()
    for i in idx:
        strings |= {m.group(1).decode('latin1') for m in NAMES.finditer(sp[i].body)}
    seqs = {src_seq[k.lower()] for k in strings if k.lower() in src_seq and k.lower() not in dst_seq}
    for i in seqs:          # a sequence names its frames: textures in XX.PCK (mine_bolt01.rgba ...)
        strings |= {m.group(1).decode('latin1') for m in NAMES.finditer(sp[i].body)}
    idx |= seqs
    copied = [sp[i] for i in sorted(idx)]          # the source level's order: dependencies first
    # textures used by the copied models (by their exact names, as the models name them)
    texnames = []
    for p in copied:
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
    src_tex = {p.name for p in vkstream.split(src_t)[0] if p.cls == 'vkDMATexture'}
    for t in sorted(strings):
        if t in src_tex and t not in texnames:
            texnames.append(t)
    # objects go in front of the first prop list (with the other models), and in front of
    # any of the family already there: a model has to come after the models it names
    dp, tail = vkstream.split(dst_d)
    ext_starts = {o.start for n, o in models.models_in(dst_d).items() if n.lower().endswith('_ext.vk')}
    at = next((i for i, o in enumerate(vk.objects(dst_d)) if o.start in ext_starts), len(dp))
    at = min([at] + [i for i, p in enumerate(dp)
                     if p.cls in ('vkModel', 'vkJointAnimation') and base_of(p) in family])
    for k, p in enumerate(copied):
        q = vkstream.Piece()
        q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path, p.data_off
        dp.insert(at + k, q)
    new_d = vkstream.join(dp, tail)
    for p in copied:
        if (p.path or '').replace(chr(92), '/').split('/')[-1].lower() in NEEDS_STANDIN_WHEELS:
            new_d = stand_in_wheels(new_d, p.path)
    # textures into XX.PCK after the last texture (where model textures live)
    tp, ttail = vkstream.split(dst_t)
    have = {p.name for p in tp if p.cls == 'vkDMATexture'}
    srcp = {p.name: p for p in vkstream.split(src_t)[0] if p.cls == 'vkDMATexture'}
    last = max(i for i, p in enumerate(tp) if p.cls == 'vkDMATexture')
    for t in texnames:
        if t in have:
            continue
        p = srcp.get(t)
        if p is None:       # named differently in the source archive: match by file name
            key = t.replace(chr(92), '/').split('/')[-1].lower()
            p = next((x for n, x in srcp.items() if n.replace(chr(92), '/').split('/')[-1].lower() == key), None)
        if p is None:
            raise KeyError(f'texture {t} not found in the source level')
        q = vkstream.Piece()
        q.cls, q.name, q.body, q.path, q.data_off = p.cls, p.name, p.body, p.path, p.data_off
        last += 1
        tp.insert(last, q)
        have.add(p.name)
    return new_d, vkstream.join(tp, ttail), [(p.path or '').split('/')[-1] for p in copied]
