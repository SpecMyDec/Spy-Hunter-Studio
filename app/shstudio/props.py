"""Adding and removing prop placements (vkModelRef nodes in a level's *_ext.vk models).

An _ext model is a vkModel whose root holds the placements:
    root header ... u32 child count (14 bytes after the root's name)
    per prop:  u32 id, u32 11, 'vkModelRef\\0', 55 00 00 03 00 00 00 00,
               u32 0 (no node name), 00 01 00 00 00 00 1b 00 01 00, u32 0 (children),
               u32 n + model name + 0, u32 render flags, 16 x f32 matrix (rows,
               translation last)
    then the root's own data (its matrix etc.)
Node ids are numbered pre-order, and in every shipped _ext model the last prop has
the highest id, so a new prop appended after it simply takes the next id and no
other id changes. Deleting a prop renumbers the props after it (all props, no
other node refers to them).
"""
import struct

from . import models, vk, vkstream

REF_HEAD = bytes.fromhex('0001000000001b0001000000')     # 10 header bytes + u32 child count 0 (first 2 bytes of count)


def _ext_object(d, ext_name):
    ms = models.models_in(d)
    if ext_name not in ms:
        raise KeyError(f'{ext_name} is not in this archive')
    return ms[ext_name]


def _layout(seg):
    """-> (root count offset, [(id, start, end, name, flags, moff)] for top-level refs, max id)"""
    root, hdrs = models.parse_tree(seg)
    if root is None:
        raise ValueError('not a model')
    byid = models.parse_tree.byid
    # root count: after 'vkModel\0', 8 version bytes, u32 n + name, 10 bytes
    # (the vkModel header has one more u32 than other nodes before its name, so
    # find the name itself; the count is 10 bytes after it)
    nm = root.name.encode('latin1') + b'\0'
    q = seg.find(nm, root.off)
    if q < 0:
        raise ValueError('root name not found')
    count_off = q + len(nm) + 10
    refs = []
    for c in root.kids:
        if c.cls != 'vkModelRef':
            refs.append((c.id, None, None, None, None, None))
            continue
        start = c.off - 8
        q = c.off + len('vkModelRef') + 1 + 8 + 4 + 10 + 4
        n = struct.unpack_from('<I', seg, q)[0]
        name = seg[q + 4:q + 4 + n - 1].decode('latin1')
        flags = struct.unpack_from('<I', seg, q + 4 + n)[0]
        moff = q + 4 + n + 4
        refs.append((c.id, start, moff + 64, name, flags, moff))
    return count_off, refs, max(byid) if byid else 1


def ref_bytes(node_id, model_name, flags, matrix16):
    n = model_name.encode('latin1') + b'\0'
    return (struct.pack('<II', node_id, 11) + b'vkModelRef\0' + bytes.fromhex('5500000300000000') +
            struct.pack('<I', 0) + bytes.fromhex('0001000000001b000100') + struct.pack('<I', 0) +
            struct.pack('<I', len(n)) + n + struct.pack('<I', flags) + struct.pack('<16f', *matrix16))


def add_ref(d, ext_name, model_name, matrix16, flags=None):
    """Return archive bytes with one more placement in ext_name. matrix16 = row-major
    4x4 (translation in the last row), like the game's own."""
    ob = _ext_object(d, ext_name)
    seg = d[ob.start:ob.end]
    count_off, refs, top = _layout(seg)
    count = struct.unpack_from('<I', seg, count_off)[0]
    if refs:
        last = refs[-1]
        if last[1] is None or last[0] != top:
            raise ValueError(f'{ext_name} does not end with a prop; cannot add to it safely')
        at = last[2]
    else:
        at = count_off + 4
    if flags is None:
        same = [r[4] for r in refs if r[3] and r[3].replace(chr(92), '/').split('/')[-1].lower() == model_name.lower()]
        allf = [r[4] for r in refs if r[4] is not None]
        flags = same[0] if same else (max(set(allf), key=allf.count) if allf else 0x14)
    nb = ref_bytes(top + 1, model_name, flags, [float(x) for x in matrix16])
    seg2 = bytearray(seg[:at] + nb + seg[at:])
    struct.pack_into('<I', seg2, count_off, count + 1)
    return d[:ob.start] + bytes(seg2) + d[ob.end:], ob.start + at + len(nb) - 64


def delete_ref(d, ext_name, moff_abs):
    """Remove the placement whose matrix starts at absolute offset moff_abs."""
    ob = _ext_object(d, ext_name)
    seg = d[ob.start:ob.end]
    count_off, refs, top = _layout(seg)
    rel = moff_abs - ob.start
    k = next((i for i, r in enumerate(refs) if r[5] == rel), None)
    if k is None:
        raise ValueError('this prop sits inside a group in ' + ext_name + '; hide it instead')
    rid, start, end = refs[k][0], refs[k][1], refs[k][2]
    later = refs[k + 1:]
    if any(r[1] is None for r in later):
        raise ValueError('props after this one are mixed with other nodes; hide it instead')
    seg2 = bytearray(seg[:start] + seg[end:])
    struct.pack_into('<I', seg2, count_off, struct.unpack_from('<I', seg2, count_off)[0] - 1)
    gap = end - start
    for r in later:
        struct.pack_into('<I', seg2, r[1] - gap, r[0] - 1)
    if any(r[0] != rid + 1 + i for i, r in enumerate(later)):
        raise ValueError('unexpected node numbering after this prop')
    return d[:ob.start] + bytes(seg2) + d[ob.end:]


def ext_models(d):
    """[{name, props, centre}] of the archive's placement models."""
    out = []
    for name, ob in models.models_in(d).items():
        if not name.lower().endswith('_ext.vk'):
            continue
        seg = d[ob.start:ob.end]
        try:
            count_off, refs, top = _layout(seg)
        except Exception:      # noqa: BLE001
            continue
        pts = [struct.unpack_from('<3f', seg, r[5] + 48) for r in refs if r[5] is not None]
        c = [sum(p[i] for p in pts) / len(pts) for i in range(3)] if pts else [0, 0, 0]
        addable = (not refs) or (refs[-1][1] is not None and refs[-1][0] == top)
        out.append({'name': name, 'props': len(pts), 'centre': c, 'addable': addable})
    return out


def copy_model(dst, src, model_name):
    """Copy the vkModel object called model_name from archive src into dst (placed
    before the first _ext model, so it is loaded before anything refers to it).
    Returns new dst bytes (unchanged if dst already has it)."""
    if model_name in models.models_in(dst):
        return dst
    sp, _ = vkstream.split(src)
    sms = models.models_in(src)
    if model_name not in sms:
        raise KeyError(model_name)
    ob = sms[model_name]
    piece = None
    off = 0
    objs = list(vk.objects(src))
    for p, o in zip(sp, objs):
        if o.start == ob.start:
            piece = p
            break
    if piece is None:
        raise ValueError('could not find the model object')
    dp, tail = vkstream.split(dst)
    dobjs = list(vk.objects(dst))
    first_ext = None
    dms = models.models_in(dst)
    ext_starts = {o.start for n, o in dms.items() if n.lower().endswith('_ext.vk')}
    for i, o in enumerate(dobjs):
        if o.start in ext_starts:
            first_ext = i
            break
    q = vkstream.Piece()
    q.cls, q.name, q.body, q.path, q.data_off = piece.cls, piece.name, piece.body, piece.path or model_name, piece.data_off
    dp.insert(first_ext if first_ext is not None else len(dp), q)
    return vkstream.join(dp, tail)


def model_textures(d, model_name):
    """Texture names a model uses (they live in the level's XX.PCK)."""
    ob = models.models_in(d)[model_name]
    r = models.read_model(d, ob)
    out = []
    for p in r['parts']:
        if p['tex']:
            k = p['tex'].replace(chr(92), '/').split('/')[-1]
            if k not in out:
                out.append(k)
    return out


def object_paths(d):
    """{model name: its source path in the stream} (e.g. ../rom/ps2/data/models/sat_comm.vk)"""
    pcs, _ = vkstream.split(d)
    objs = list(vk.objects(d))
    byoff = {ob.start: n for n, ob in models.models_in(d).items()}
    out = {}
    for p, o in zip(pcs, objs):
        n = byoff.get(o.start)
        if n and p.path:
            out[n] = p.path
    return out


def ref_name(d, ext_name, model_name):
    """The name a vkModelRef uses: the referenced vkModel's own name, exactly (shipped
    files: castle_lasers' model is even named with its relative path,
    the same string its placements use). The model must load before the _ext model."""
    return model_name


def ensure_before(d, model_name, ext_name):
    """Move the model object in front of the _ext model if it comes after it (the
    game resolves a placement against models already loaded; a later one crashes
    the level load - tested in PCSX2)."""
    objs = list(vk.objects(d))
    ms = models.models_in(d)
    idx = {o.start: i for i, o in enumerate(objs)}
    mi, ei = idx[ms[model_name].start], idx[ms[ext_name].start]
    if mi < ei:
        return d
    pcs, tail = vkstream.split(d)
    piece = pcs.pop(mi)
    pcs.insert(ei, piece)
    return vkstream.join(pcs, tail)


def ext_for_offset(d, moff):
    """Name of the _ext model whose bytes contain absolute offset moff."""
    for n, ob in models.models_in(d).items():
        if n.lower().endswith('_ext.vk') and ob.start <= moff < ob.end:
            return n
    return None


def read_ref(d, moff):
    """(model name, flags, matrix16) of the placement whose matrix starts at moff."""
    m = list(struct.unpack_from('<16f', d, moff))
    flags = struct.unpack_from('<I', d, moff - 4)[0]
    # name: u32 n + name + 0 right before the flags
    e = moff - 4
    for back in range(2, 200):
        q = e - back - 4
        n = struct.unpack_from('<I', d, q)[0]
        if n == back and d[e - 1] == 0:
            return d[q + 4:e - 1].decode('latin1'), flags, m
    raise ValueError('could not read that prop')


def _rename_tex_nodes(body, mapping):
    """Rewrite the names of vkDMATexture nodes inside one vkModel object body
    (u32 length-prefixed strings right after 'vkDMATexture\0' + 4 version bytes)."""
    out = bytearray(body)
    pos = []
    i = 0
    key = b'vkDMATexture\0'
    while True:
        i = out.find(key, i)
        if i < 0:
            break
        o = i + len(key) + 4
        n = struct.unpack_from('<I', out, o)[0]
        if 1 < n < 256:
            name = bytes(out[o + 4:o + 4 + n - 1]).decode('latin1')
            pos.append((o, n, name))
        i += len(key)
    for o, n, name in reversed(pos):
        new = mapping.get(name)
        if new is None:
            continue
        nb = new.encode('latin1') + b'\0'
        out[o:o + 4 + n] = struct.pack('<I', len(nb)) + nb
    return bytes(out)


def level_dirs(d):
    """(models dir, textures dir) of a level, from its _ext models' paths,
    e.g. ('../rom/ps2/data/levels/new_provinggrounds/models/', '.../new_provinggrounds/textures/')."""
    import posixpath
    paths = object_paths(d)
    for n, pth in paths.items():
        if n.lower().endswith('_ext.vk'):
            mdir = posixpath.dirname(pth.replace(chr(92), '/')) + '/'
            return mdir, posixpath.dirname(mdir.rstrip('/')) + '/textures/'
    return None, None


def import_model(dst_d, dst_t, src_d, src_t, model_name, _orig=None):
    """Copy a model from another level so it looks native to this one: the model
    object gets this level's model folder as its path, its texture nodes become
    '../textures/<file>' and the textures are added to this level's XX.PCK with
    this level's texture folder (the engine finds models and textures through the
    level's folders; foreign paths crash the level load - tested in PCSX2).
    What the model names and this level lacks comes along: its debris model
    (<name>_pieces.vk: 297 library models have one), animations and texture sequences,
    each read before the model (the game looks names up as it reads; without them the
    level stopped loading halfway). Returns (new D.PCK bytes, new XX.PCK bytes)."""
    import re
    from . import aitypes
    if model_name in models.models_in(dst_d):
        return dst_d, dst_t
    orig = dst_d if _orig is None else _orig

    def base(x):
        return (x or '').replace(chr(92), '/').split('/')[-1].lower()
    sp0 = vkstream.split(src_d)[0]
    bodyp = next((q for q in sp0 if q.cls == 'vkModel' and base(q.path) == model_name.lower()), None)
    seqs = []
    if bodyp is not None:
        names = {base(m.group(1).decode('latin1')) for m in re.finditer(rb'([A-Za-z0-9_./\\-]+\.(?:vk|vkanim))\x00', bodyp.body)}
        smodels = {k.lower(): k for k in models.models_in(src_d)}
        for n in sorted(names - {model_name.lower()}):
            have = {k.lower() for k in models.models_in(dst_d)} | {base(q.path) for q in vkstream.split(dst_d)[0]}
            if n in have:
                continue
            if n.endswith('.vk') and n in smodels:
                dst_d, dst_t = import_model(dst_d, dst_t, src_d, src_t, smodels[n], orig)
            elif n.endswith('.vkanim'):
                ap = next((q for q in sp0 if base(q.path) == n), None)
                if ap is not None:
                    dp0, tail0 = vkstream.split(dst_d)
                    ex0 = {o.start for k, o in models.models_in(dst_d).items() if k.lower().endswith('_ext.vk')}
                    fe = next((i for i, o in enumerate(vk.objects(dst_d)) if o.start in ex0), len(dp0))
                    q0 = vkstream.Piece()
                    q0.cls, q0.name, q0.body, q0.path, q0.data_off = ap.cls, ap.name, ap.body, ap.path, ap.data_off
                    dp0.insert(fe, q0)
                    dst_d = vkstream.join(dp0, tail0)
        seqs = [m.group(1).decode('latin1') for m in aitypes.NAMES.finditer(bodyp.body)
                if m.group(1).lower().endswith(b'.vkts')]
    mdir, tdir = level_dirs(dst_d)
    if not mdir:
        raise ValueError('this level has no prop lists to learn its folders from')
    texs = model_textures(src_d, model_name)
    # the model's texture node names as stored (with their folders) -> native names
    sms = models.models_in(src_d)
    ob = sms[model_name]
    seg = src_d[ob.start:ob.end]
    root, hdrs = models.parse_tree(seg)
    mapping = {}
    for nd in models.parse_tree.byid.values():
        if nd.cls == 'vkDMATexture' and nd.name:
            mapping[nd.name] = '../textures/' + nd.name.replace(chr(92), '/').split('/')[-1]
    # model piece
    sp, _ = vkstream.split(src_d)
    piece = next(q for q, o in zip(sp, vk.objects(src_d)) if o.start == ob.start)
    q = vkstream.Piece()
    q.cls, q.name, q.data_off = piece.cls, piece.name, piece.data_off
    q.body = _rename_tex_nodes(piece.body, mapping)
    q.path = mdir + model_name
    dp, tail = vkstream.split(dst_d)
    ext_starts = {o.start for n, o in models.models_in(dst_d).items() if n.lower().endswith('_ext.vk')}
    first_ext = next((i for i, o in enumerate(vk.objects(dst_d)) if o.start in ext_starts), len(dp))
    dp.insert(first_ext, q)
    new_d = vkstream.join(dp, tail)
    # textures into XX.PCK (after the last texture, as model textures are), renamed
    tp, ttail = vkstream.split(dst_t)
    have = vkstream.texture_names(tp)
    srcp = {x.name.replace(chr(92), '/').split('/')[-1].lower(): x for x in vkstream.split(src_t)[0] if x.cls == 'vkDMATexture'}
    last = max(i for i, x in enumerate(tp) if x.cls == 'vkDMATexture')
    for t in texs:
        k = t.lower()
        if k in have:
            continue
        if k not in srcp:
            raise KeyError(f'texture {t} not found in the source level')
        sx = srcp[k]
        nq = vkstream.Piece()
        nq.cls, nq.data_off = sx.cls, sx.data_off
        # the object's own name sits in its header: rewrite it there too
        new_name = '../textures/' + t
        nq.body = _rename_object_name(sx.body, sx.name, new_name)
        nq.name = new_name
        nq.path = tdir + t
        last += 1
        tp.insert(last, nq)
    new_t = vkstream.join(tp, ttail)
    if seqs:                       # its texture sequences (in front of it, with their frames)
        new_d, new_t, _got = aitypes.add_sequences(new_d, new_t, src_d, src_t, seqs)
    new_d, _moved = aitypes.fix_order(new_d, orig)    # every copy after what it names
    return new_d, new_t


def _rename_object_name(body, old, new):
    """The top-level object header holds its name as u32 n + name + 0 (after the
    class name and 8 bytes); replace it."""
    ob = next(vk.objects(body))
    p = body.find(old.encode('latin1') + b'\0', 0, (ob.data_off or len(body)))
    if p < 4:
        return body
    n = struct.unpack_from('<I', body, p - 4)[0]
    if n != len(old) + 1:
        return body
    nb = new.encode('latin1') + b'\0'
    return body[:p - 4] + struct.pack('<I', len(nb)) + nb + body[p + n:]
