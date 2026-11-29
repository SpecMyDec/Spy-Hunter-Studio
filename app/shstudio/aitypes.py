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


def type_pieces(d, model):
    """Indices of the archive's objects that belong to a type with this model."""
    stem = _stem(model).lower()
    want = {stem + '.vk', stem + '_pieces.vk', stem + '_wheels.vk', stem + '_wheels_blur.vk', stem + '.vkanim'}
    pcs, _ = vkstream.split(d)
    out = []
    for i, p in enumerate(pcs):
        base = (p.path or '').replace(chr(92), '/').split('/')[-1].lower()
        if base in want and p.cls in ('vkModel', 'vkJointAnimation'):
            out.append(i)
    return out


def has_type(d, model):
    return model in models.models_in(d)


def import_type(dst_d, dst_t, src_d, src_t, model):
    """Copy a type's objects (and the textures they use) from one level into another.
    Only what the level lacks is copied, so a type copied in by an older version that
    missed a dependency gets it on the next save. Returns (new D.PCK, new XX.PCK,
    [copied object names])."""
    sp, _ = vkstream.split(src_d)
    idx = type_pieces(src_d, model)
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
