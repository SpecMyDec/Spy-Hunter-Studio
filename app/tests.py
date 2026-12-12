"""Self-checks run before every build. Needs the Spy Hunter (USA) ISO (path from
SHS_ISO or the default location). Checks that every file format the Studio
edits round-trips byte-exact and that a built disc reads back correctly."""
import os
import struct
import sys
import tempfile
import json
import math
import shutil

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shstudio import aitypes, animations, audio, gametext, hitpoints, images, levelscale, pgcode, props, vk, iso as isomod, leveledit, models, objtxt, tables, texture, track, vkstream, water, world  # noqa: E402
from shstudio.project import DEFAULT_ISO, LEVELS, Project  # noqa: E402


def main():
    path = os.environ.get('SHS_ISO', DEFAULT_ISO)
    if not os.path.isfile(path):
        print('tests skipped: ISO not found at', path)
        return
    disc = isomod.Iso(path)
    n = 0
    for e in disc.files():
        p = e.path.upper()
        name = p.split('/')[-1]
        if p.endswith('.TXT') and ('OBJ' in name):
            raw = disc.read_file(e.path)
            assert objtxt.write(objtxt.parse(raw.decode('latin1'))).encode('latin1') == raw, p
            n += 1
        elif 'NPC' in name and p.endswith('.TXT'):
            t = disc.read_file(e.path).decode('latin1')
            assert tables.write_npc(t, tables.parse_npc(t)) == t, p
            n += 1
        elif 'PFX' in name and p.endswith('.TXT'):
            t = disc.read_file(e.path).decode('latin1')
            assert tables.write_pfx(t, tables.parse_pfx(t)) == t, p
            n += 1
        elif p.endswith('.AI'):
            assert track.splines(disc.read_file(e.path)), p
            n += 1
    t = disc.read_file('DATA/DAMAGE.TXT').decode('latin1')
    assert tables.write_damage(t, tables.parse_damage(t)['rows']) == t
    t = disc.read_file('DATA/TARGET.TXT').decode('latin1')
    assert tables.write_targets(t, tables.parse_targets(t)) == t
    d = disc.read_file('DATA/MENU.PCK')
    ts, bad = texture.textures(d)
    assert len(ts) == 118 and not bad
    t0 = ts[0]
    patches = texture.encode(d, t0, texture.to_image(d, t0))
    assert len(texture.apply_patches(d, patches)) == len(d)
    # world geometry: every level archive parses, and OBJ export -> import is a no-op
    nworld = 0
    for e in disc.files():
        p = e.path.upper()
        if p.endswith('.PCK') and not p.endswith('D.PCK') and not p.startswith('DATA/'):
            wd = disc.read_file(e.path)
            w = world.parse(wd)
            assert len(w.meshes) > 1000, p
            # full vkTrack read/write is byte-exact, and the archive splits/joins exactly
            le = leveledit.LevelEdit(wd)
            assert vkstream.join(le.pieces, le.tail_path) == wd, p
            body = le.pieces[le.ti].body
            assert le.track.serialize() == body[le.pieces[le.ti].data_off:], p
            assert len(le.ids) == len(w.meshes), p
            # every shipped level is already in the game's material/texture order
            assert leveledit.normalize_archive(wd) is wd, p
            nworld += 1
    # edit -> undo gives the original bytes back; collision trees rebuild
    le = leveledit.LevelEdit(disc.read_file('FR1/FR1.PCK'))
    orig = le.data
    import numpy as _np
    T = _np.eye(4); T[3, :3] = [0, 0, 3]
    le.transform([0, 5], T)
    le.add_shape('block', T, (5, 5, 5), -2, [disc.read_file('EN2/EN2.PCK')])
    assert len(le.ids) == len(world.parse(le.data).meshes)
    le.do_undo(); le.do_undo()
    assert le.data == orig
    # a library model placed early in the level keeps the game's order (else no world is drawn)
    src = disc.read_file('GE1/GE1D.PCK')
    T2 = _np.eye(4); T2[3, :3] = le.track.groups[3].bbox()[0]
    nmat = len(le.track.mat_raw)
    mats0 = list(le.track.mat_raw)
    le.place_model(src, '18_wheeler.vk', disc.read_file('GE1/GE1.PCK'), T2)
    assert leveledit.normalize_archive(le.data) is le.data
    assert le.track.mat_raw[:nmat] == mats0 and leveledit._walk(le.track.groups) is None
    # a collision change on an early mesh is moved to the end instead of breaking the order
    le.set_collision([0], -2)
    assert le.track.mat_raw[:nmat] == mats0 and leveledit._walk(le.track.groups) is None
    assert le.last_ids and all(leveledit._flag_surface(le.track.mat_info[le.mesh(i).mat]['flags']) == -2 for i in le.last_ids)
    le.do_undo()
    le.do_undo()
    assert le.data == orig
    # models, props and water read
    dd = disc.read_file('FR1/FR1D.PCK')
    ms = models.models_in(dd)
    r = models.read_model(dd, ms['aston_wheels.vk'])
    assert len(r['parts']) == 4
    assert len(models.read_model(dd, ms['gorge_ext.vk'])['refs']) == 8
    assert len(water.parse(disc.read_file('FR1/FR1.WTR'))) == 3
    wd = disc.read_file('FR1/FR1.PCK')
    w = world.parse(wd)
    obj, _ = world.to_obj(wd, w)
    nd, changed, skipped = world.from_obj(wd, w, obj)
    assert nd == wd and changed == 0 and not skipped
    moved = world.translate_mesh(wd, w, 0, 1, 2, 3)
    assert len(moved) == len(wd) and moved != wd
    # audio: the MPK rebuilds byte-exact, every sound decodes, replacements keep the format
    mpk = disc.read_file('DATA/AUDIO.MPK')
    ents = audio.parse(mpk)
    assert len(ents) == 363 and audio.build(mpk, {}) == mpk
    nsnd = 0
    for e in ents:
        b = mpk[e.off:e.off + e.size]
        if audio.info(b)['kind'] == 'other':
            continue
        pcm, rate = audio.decode(b)
        assert len(pcm) and rate in (8000, 11025, 22050, 44100, 48000), e.name
        nsnd += 1
    assert nsnd == 359
    for nm in ('sfx/FE_Back.vag', 'mc3/Turns - caution left turn ahead.mc3'):
        e = next(x for x in ents if x.name == nm)
        b = mpk[e.off:e.off + e.size]
        pcm, rate = audio.decode(b)
        nb = audio.encode_like(b, pcm, rate)
        assert audio.info(nb)['rate'] == audio.info(b)['rate'] and nb[:4] == b[:4]
        p2, _ = audio.decode(nb)
        n2 = min(len(p2), len(pcm))
        err = ((p2[:n2].astype(float) - pcm[:n2]) ** 2).mean() / max((pcm.astype(float) ** 2).mean(), 1)
        assert err < 0.01, (nm, err)          # better than 20 dB
        if nm.endswith('.vag'):               # the game's block flags: 6 first, 3 last sound block, 1 end, 07 trailer
            blk = nb[0x30:]
            assert blk[1] == 6 and blk[-16 * 2 + 1] == 1 and blk[-16:] == bytes.fromhex('0007' + '77' * 14)
    rb = audio.build(mpk, {ents[-1].index: b'x' * 10})
    assert audio.parse(rb)[-1].size == 10
    # animations: every vkJointAnimation parses to its exact end
    nanim = 0
    for e in disc.files():
        if e.path.upper().endswith('.PCK'):
            for p in vkstream.split(disc.read_file(e.path))[0]:
                if p.cls == 'vkJointAnimation':
                    a = animations.parse(p.body, p.data_off)
                    assert a.end == len(p.body) and a.joints, e.path
                    nanim += 1
    assert nanim == 463
    # the spy car's whole tree (car, boat, bike) is read
    dd = disc.read_file('PG1/PG1D.PCK')
    r = models.read_model(dd, models.models_in(dd)['interceptor.vk'])
    names = {n['name'] for n in r['nodes']}
    assert {'hull', 'bike_jetski', 'rf_carwheel', 'car_boat'} <= names
    # props: adding then deleting a placement gives the original bytes, in every level's prop lists
    nprop = 0
    for code, _ in LEVELS:
        dd = disc.read_file(f'{code}/{code}D.PCK')
        for e in props.ext_models(dd):
            if not e['addable']:
                continue
            some = next(n for n in models.models_in(dd) if not n.endswith('_ext.vk'))
            d2, moff = props.add_ref(dd, e['name'], some, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1, 2, 3, 1])
            assert props.read_ref(d2, moff)[0] == some and props.delete_ref(d2, e['name'], moff) == dd, (code, e['name'])
            nprop += 1
    assert nprop >= 70
    pd = disc.read_file('PG1/PG1D.PCK')
    nd, nt = props.import_model(pd, disc.read_file('PG1/PG1.PCK'), disc.read_file('FR1/FR1D.PCK'), disc.read_file('FR1/FR1.PCK'), 'sign_speed30.vk')
    assert props.object_paths(nd)['sign_speed30.vk'].endswith('new_provinggrounds/models/sign_speed30.vk')
    assert 'sign_back.rgb' in vkstream.texture_names(vkstream.split(nt)[0])
    moved = props.ensure_before(pd, 'sat_comm.vk', 'oval_ext.vk')
    order = [o.start for o in vk.objects(moved)]
    ms2 = models.models_in(moved)
    assert order.index(ms2['sat_comm.vk'].start) < order.index(ms2['oval_ext.vk'].start)
    # full-screen images: all decode and re-encode byte-exact (rows bottom-up, RLE planes)
    scr = images.list_screens(disc.read_file)
    assert len(scr) == 9
    for it in scr:
        d = disc.read_file(it['path'])
        ob = dict(images.find(d))[it['index']]
        px, _ = images.decode(d, ob)
        assert px.shape == (448, 640, 4) and images.replace(d, ob, px)[0] == d, it
    # game text: 14 missions; an edit reaches all 12 copies and keeps the program size
    elf = disc.read_file('SLUS_200.56')
    gt = gametext.GameText(elf)
    assert len(gt.to_json()['missions']) == 14
    nd = gt.replace('SHOOT ALL TARGETS (9)', 'TEST LINE')
    assert len(nd) == len(elf) and nd.count(b'TEST LINE\0') == elf.count(b'SHOOT ALL TARGETS (9)\0') == 12
    # hit points: 69 vehicle types + 3 code constants, write/restore is exact
    hp = hitpoints.read(elf)
    assert len(hp['vehicles']) == 69 and [c['value'] for c in hp['constants']] == [5.0, 15.0, 20.0]
    e2 = hitpoints.write(elf, {36: 99}, {0x1df87c: 50})
    assert hitpoints.read(e2)['vehicles'][36]['hp'] == 99 and hitpoints.write(e2, {36: 20}, {0x1df87c: 5}) == elf
    # AI types: a type another level ships is copied in whole (model, pieces, wheels, anim, textures)
    bt = aitypes.bot_types(elf)
    assert bt['Road_Lord']['model'] == 'road_lord.vk' and len(bt) == 69
    pd, pt = disc.read_file('PG1/PG1D.PCK'), disc.read_file('PG1/PG1.PCK')
    nd, nt, cop = aitypes.import_type(pd, pt, disc.read_file('GE1/GE1D.PCK'), disc.read_file('GE1/GE1.PCK'), 'road_lord.vk')
    assert aitypes.has_type(nd, 'road_lord.vk') and len(cop) == 5 and len(nt) > len(pt)
    # a type's models that name other models bring those along (the 18-wheeler's boat_piece.vk)
    _, _, cop = aitypes.import_type(pd, pt, disc.read_file('GE1/GE1D.PCK'), disc.read_file('GE1/GE1.PCK'), '18_wheeler.vk')
    assert cop[0] == 'boat_piece.vk' and '18_wheeler.vk' in cop
    # the Proving Grounds traffic-list patch, and back
    for code in pgcode.LEVEL_CLASS:
        ep = pgcode.npc_patch(elf, code)
        assert pgcode.npc_patched(ep, pgcode.LEVEL_CLASS[code]) and pgcode.npc_restore(ep, elf, code) == elf
        # skip a target/barrel with no road under it instead of quitting, and back
        en, k = pgcode.nohit_patch(elf, code)
        assert k == 2 and pgcode.nohit_patched(en, code) and not pgcode.nohit_patched(elf, code)
        assert pgcode.nohit_restore(en, elf, code) == elf
        # every drop point of the shipped level has road under it
        r = pgcode.check_drops(disc.read_file(f'{code}/{code}.PCK'), elf, code)
        assert r['total'] > 200 and not r['missed'], (code, r['missed'][:3])
    # ... and moving the road from under one is caught
    e_ = leveledit.LevelEdit(pt)
    _, x_, y_ = pgcode.drop_points(elf, 'PG1')[0][0]
    under = [i for i in range(len(e_.ids)) if e_.mesh(i).collide
             and e_.mesh(i).v['p'][:, 0].min() <= x_ <= e_.mesh(i).v['p'][:, 0].max()
             and e_.mesh(i).v['p'][:, 1].min() <= y_ <= e_.mesh(i).v['p'][:, 1].max()]
    mv = np.eye(4)
    mv[3, 0] = 40
    assert pgcode.check_drops(e_.transform(under, mv), elf, 'PG1')['missed']
    # the spy car's multi-pass shaders give every part a texture, and stacked transforms read right
    rr = models.read_model(pd, models.models_in(pd)['interceptor.vk'])
    assert all(p['tex'] for p in rr['parts'])
    gm = next(n for n in rr['nodes'] if n['name'] == 'r_gun_main')
    assert abs(gm['local'][3][0] - 0.03) < 0.01
    # level scale: AI driving line points and the water grid follow the factor about the pivot
    ai = disc.read_file('PG1/PG1.AI')
    piv = [10.0, 20.0, 0.0]
    a2, nspl = levelscale.scale_ai(ai, 2.0, piv)
    assert nspl and len(a2) == len(ai)
    p1, p2 = track.splines(ai)[0][1][1], track.splines(a2)[0][1][1]
    assert all(abs((p2[k] - piv[k]) - 2 * (p1[k] - piv[k])) < 0.05 for k in range(3))
    wt = disc.read_file('PG1/PG1.WTR')
    w2, nw = levelscale.scale_water(wt, 2.0, piv)
    g1, g2 = water.parse(wt)[0], water.parse(w2)[0]
    assert nw and g2['W'] == 2 * g1['W'] and g2['H'] == 2 * g1['H']
    # a dense AI line (1 point per unit) is resampled; no line name is lost
    ag = disc.read_file('GE1/GE1.AI')
    ag2, _ = levelscale.scale_ai(ag, 2.0, piv)
    assert len(ag2) > len(ag) and ag2.count(b'lineSplineNode') == ag.count(b'lineSplineNode')
    # the level-intro camera keys (distance along their line) follow the scale
    a1 = levelscale.first_length(ai)
    assert abs(levelscale.first_length(a2) - 2 * a1) < 0.01 * a1
    pk = levelscale._key_block(ai, ai.rindex(b'lineSplineNode'), struct.unpack_from('<f', ai, ai.rindex(b'lineSplineNode') + 17)[0])
    assert pk, 'PG1 camera keys not found'
    s0, nk = pk
    last = lambda d: struct.unpack_from('<f', d, s0 + 10 + 8 * (nk - 1) + 4)[0]
    assert abs(last(a2) - 2 * last(ai)) < 0.01
    # Proving Grounds positions in the program: x2 then restore is exact
    for cls, n in (('16ShProvingGrounds', 114), ('17ShProvingGrounds2', 73)):
        assert len(pgcode.sites(elf, cls)) == n, cls
        e2, k = pgcode.scale(elf, cls, 2.0, elf)
        assert k == n and e2 != elf and pgcode.restore(e2, elf, cls) == elf
    # a disc with grown files AND a new file in the same folder reads back exactly
    with tempfile.TemporaryDirectory() as tmp:
        want = {'PG1/PG1D.PCK': pd + b'\0' * 70000, 'PG1/OBJECTS.TXT': disc.read_file('PG1/OBJECTS.TXT') + b'\r\n' * 3000,
                'PG1/NPC.TXT': b'civilian   NPC_18_Wheeler   1\r\n',
                'TEST/TEST.AI': b'x' * 5000, 'TEST/OBJECTS.TXT': b'StartPos 0 {\n}\n'}      # a new folder too
        out = os.path.join(tmp, 't.iso')
        isomod.build(path, out, want)
        b2 = isomod.Iso(out)
        assert all(b2.read_file(k) == v for k, v in want.items())
        assert all(b2.read_file(e.path) == disc.read_file(e.path) for e in disc.files()
                   if e.path.startswith(('PG1/', 'VE2/', 'MOVIES/M_')) and e.path not in want)
        assert sorted(e.path for e in b2.entries.values() if e.isdir) == sorted(
            [e.path for e in disc.entries.values() if e.isdir] + ['TEST'])
        b2.close()
    with tempfile.TemporaryDirectory() as tmp:
        pr = Project(tmp)
        pr.set('iso', path)
        for code, _ in LEVELS:
            assert pr.level_files(code)['objects'], code
        # animation export: the spy car with all of its animations as a valid .glb
        import json as _json
        from shstudio.api import Api
        api = Api(tmp)
        api._p.set('iso', path)
        m = next(m for m in api.anim_catalog('PG1/PG1D.PCK')['models'] if m['name'] == 'interceptor.vk')
        glb, na = api._anim_glb('PG1/PG1D.PCK', 'interceptor.vk', m['anims'], 'escape')
        magic, ver, total = struct.unpack_from('<III', glb, 0)
        jl = struct.unpack_from('<I', glb, 12)[0]
        gj = _json.loads(glb[20:20 + jl])
        assert magic == 0x46546C67 and ver == 2 and total == len(glb)
        assert na == len(m['anims']) == len(gj['animations']) and len(gj['images']) >= 2
        # new level from an .obj: a small textured model replaces PG1, every face collides,
        # the start lands on it, water/props/enemies are cleared
        from shstudio import leveledit as _le
        from PIL import Image as _Im
        od = os.path.join(tmp, 'objsrc')
        os.makedirs(od)
        _Im.new('RGB', (64, 64), (90, 90, 90)).save(os.path.join(od, 'road.png'))
        with open(os.path.join(od, 'm.mtl'), 'w') as f:
            f.write('newmtl Road|map_Kd road.png|newmtl Grass_nocol|Kd 0 1 0|'.replace('|', chr(10)))
        with open(os.path.join(od, 'm.obj'), 'w') as f:
            f.write(('mtllib m.mtl|v -50 0 50|v 50 0 50|v 50 0 -50|v -50 0 -50|v -50 5 50|v 50 5 50|'
                     'vt 0 0|vt 1 0|vt 1 1|vt 0 1|usemtl Road|f 1/1 2/2 3/3 4/4|usemtl Grass_nocol|f 1 2 6 5|')
                    .replace('|', chr(10)))
        r = api.build_level_obj('PG1', False, os.path.join(od, 'm.obj'), {})
        assert r.get('ok'), r
        rp = r['report']
        assert rp['triangles'] == 4 and rp['textures'] == 1 and not rp['missing_textures'], rp
        e = _le.LevelEdit(api._p.read('PG1/PG1.PCK'))
        assert all(m.collide for g in e.track.groups for m in g.meshes)   # every group keeps a tree
        surfs = {_le._flag_surface(e.track.mat_info[m.mat]['flags']) for g in e.track.groups for m in g.meshes}
        assert -1 in surfs and len(surfs) > 1        # the *nocol* material is drive-through
        sx, sy, sz = rp['start']
        assert -50 <= sx <= 50 and -50 <= sy <= 50 and 0.5 < sz < 2, rp['start']
        st = next(b for b in api.level_load('PG1', False)['blocks'] if b['kind'] == 'StartPos')
        assert abs(float(dict(st['fields'])['XYZ'].split()[0]) - sx) < 0.01
        assert not any(w['mask'].any() for w in water.parse(api._p.read('PG1/PG1.PCK')))
        assert pgcode.nohit_patched(api._p.read('SLUS_200.56'), 'PG1')
        assert aitypes.NOT_ON_DISC <= aitypes.blocked('PG1')
        # auto slopes: a 1-unit step between two floors gets one, a 5-unit cliff does not
        from shstudio import objlevel as _ol

        def _steps(h):
            Pp = np.array([[-10, -10, 0], [10, -10, 0], [10, 0, 0], [-10, 0, 0],      # low floor
                           [-10, 0, h], [10, 0, h], [10, 10, h], [-10, 10, h],        # high floor
                           [-10, 0, 0], [10, 0, 0], [10, 0, h], [-10, 0, h]], float)  # riser
            tt = [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7), (8, 9, 10), (8, 10, 11)]
            return _ol.step_ramps(Pp, tt, 1.5)
        q = _steps(1.0)
        assert q and all(abs(r[0, 2] - 1.02) < 1e-6 and abs(r[3, 2]) < 1e-6 for r in q), q
        assert all(r[3, 1] < -2.9 for r in q)          # runs 3 units out over the low floor
        assert _steps(5.0) == []
        # the .blend named in a Blender .mtl, found beside the .obj
        open(os.path.join(od, 'scene.blend'), 'wb').close()
        assert _ol.blend_of(os.path.join(od, 'm.obj'), "# Blender 4.5 MTL File: 'scene.blend'\n") == os.path.join(od, 'scene.blend')
        # texture budget: many big pictures are shrunk so the new textures fit
        _imgs = {f't{k}.png': _Im.new('RGBA', (512, 512), (k, 90, 90, 255)) for k in range(40)}
        _obj = ['v 0 0 0', 'v 10 0 0', 'v 10 10 0']
        _mtl = []
        for k in range(40):
            _obj += [f'usemtl M{k}', 'f 1 2 3']
            _mtl += [f'newmtl M{k}', f'map_Kd t{k}.png']
        _nd, _rp = _ol.build(api._p.read('PG1/PG1.PCK', original=True), chr(10).join(_obj), chr(10).join(_mtl),
                             _imgs, up='z', tex_budget=1024 * 1024)
        assert _rp['textures'] == 40 and _rp['texture_kb'] <= 1024 and _rp['textures_reduced'] > 0, _rp
        # debug mod: patches and restores exactly, leaves the Proving Grounds patches alone,
        # and goes into a build only when the setting is on
        from shstudio import debugmod
        _orig = api._p.read('SLUS_200.56', original=True)
        _d = debugmod.patch(_orig)
        assert debugmod.is_patched(_d) and not debugmod.is_patched(_orig) and len(_d) == len(_orig)
        assert debugmod.restore(_d, _orig) == _orig and debugmod.patch(_d) == _d
        _pg = pgcode.nohit_patch(_orig, 'PG1')[0]
        _both = debugmod.patch(_pg)
        assert pgcode.nohit_patched(_both, 'PG1') and debugmod.is_patched(_both)
        _blob, _fr, _nc = debugmod.build_code()
        # player car per level: spy car and stages, patch in and out, models copied
        from shstudio import playercar
        _p1 = playercar.set_level(_orig, _orig, 1, 2)
        assert playercar.is_patched(_p1) and playercar.get(_p1, 1) == 2 and playercar.get(_p1, 7) == 0
        assert playercar.set_level(_p1, _orig, 1, 0) == _orig
        assert playercar.effective(1, 0) == 1 and playercar.effective(7, 0) == 2 and playercar.effective(7, 1) == 1
        _p2 = playercar.set_level(_orig, _orig, 3, 0, (1, 0, 2))
        assert playercar.stages(_p2, 3) == (1, 0, 2) and playercar.get(_p2, 3) & playercar.STAGED
        assert playercar.set_level(_p2, _orig, 3, 0) == _orig
        _r = api.player_car_set('GE1', 2)
        assert _r['effective'] == 2 and any('interceptor2.vk' in c for c in _r['copied'])
        assert any('rear_gun' in c for c in _r['copied'])
        assert playercar.get(api._p.read('SLUS_200.56'), 2) == 2
        # stages: start in a vehicle, the spy car at the 1st van, another vehicle at the 2nd
        _r = api.player_car_set('PG1', 0, ['Hummer_Nostra', None, 'Bullet_Bike'])
        assert _r['stages'] == ['Hummer_Nostra', None, 'Bullet_Bike'] and not _r.get('error'), _r
        _ms = models.models_in(api._p.read('PG1/PG1D.PCK'))
        assert {'player.vk', 'player_wheels_blur.vk', 'player2.vk', 'player2_wheels_blur.vk'} <= set(_ms)
        assert playercar.stages(api._p.read('SLUS_200.56'), 1) == (1, 0, 2)
        assert api.player_car_set('VE1', 0, ['Bullet_Bike', 'Hummer_Nostra', 'Road_Lord']).get('error')
        _r = api.player_car_set('KW1', 0, [None, 'Bullet_Bike', 'Bullet_Bike'])
        assert _r['stages'] == [None, 'Bullet_Bike', 'Bullet_Bike'], _r
        # the Sedan: KW2 holds its water mine's mine_bolt.vkts inside another object, so it
        # comes from a level it can be copied from whole (a 1.8.2 copy crashed PG1 on load)
        from shstudio import aitypes as _at
        _seq0 = set(_at.missing_sequences(api._p.read('PG1/PG1D.PCK', original=True)))
        _r = api.player_car_set('PG1', 0, [None, 'Soldier', 'Sedan'])
        assert not _r.get('error') and not any('from KW2' in c for c in _r['copied']), _r
        assert set(_at.missing_sequences(api._p.read('PG1/PG1D.PCK'))) <= _seq0
        # AI road graph: every level reads and writes back byte for byte, unedited saves
        # are identical, segments the game program names cannot be deleted
        from shstudio import aifile
        _elf0 = api._p.read('SLUS_200.56', original=True)
        for _c, _n in LEVELS:
            _d = api._p.read(f'{_c}/{_c}.AI', original=True)
            _ai = aifile.parse(_d)
            assert aifile.write(_ai) == _d, _c
            _rq = aifile.required_names(_elf0, _ai, _c)
            assert set(_rq) == set(aifile.needed(_c)) & {x['name'] for x in _ai['segments']}, _c
            _cl = aifile.to_client(_ai, _rq)['segments']
            assert aifile.from_client(_ai, _cl, _rq) == _d, _c
            if _rq:
                try:
                    aifile.from_client(_ai, [s for s in _cl if s['name'] != _rq[0]], _rq)
                    raise AssertionError(f'{_c}: a needed segment was deleted')
                except ValueError:
                    pass
        # only what the game really looks up is needed: PG1 keeps 10 of 12, Key West 1 just 1
        assert len(aifile.required_names(_elf0, aifile.parse(api._p.read('KW1/KW1.AI', original=True)), 'KW1')) == 1
        _x = api.level_extras('PG1')
        assert len(_x['ai']) == 12 and sum(a['required'] for a in _x['ai']) == 10 and len(_x['props']) > 500
        assert all(len(p['xyz']) == 3 for p in _x['props'])
        # several props moved together in one write (each its own world change)
        _pp = _x['props'][:2]
        _T = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [10, -5, 2, 1]]
        api.prop_transform_many('PG1', False, [[q['moff'], None, _T] for q in _pp])
        _y = {q['moff']: q['xyz'] for q in api.level_extras('PG1')['props']}
        for q in _pp:
            assert all(abs(_y[q['moff']][k] - q['xyz'][k] - (10, -5, 2)[k]) < 1e-3 for k in range(3)), (q, _y[q['moff']])
        api.level_revert('PG1', False)
        # Level tab (levelmods): music / sky / weapons live in the program, the sun in XXD.PCK;
        # every level reads the game's own values, swarm ammo is stored / 4 and capped at
        # what the HUD dial shows, a level revert puts everything back
        from shstudio import levelmods as _lm
        for _c, _n in LEVELS:
            _st = api.level_settings(_c)
            assert _st['music'] == _st['music_default'] is not None and _st['sky'] == _st['sky_default'] in _lm.SKIES, _c
            assert not _st['weapons_own'] and _st['weapons'] == _st['weapons_default'], _c
        assert api.level_music_set('VE1', 15)['settings']['music'] == 15
        assert api.level_sky_set('VE1', 'mid_dusk.vk')['settings']['sky'] == 'mid_dusk.vk'
        assert api.level_settings('VE2')['sky'] == 'france_dawn.vk'            # shares VE1's string: untouched
        _w = dict(api.level_settings('VE1')['weapons'], missile=9, flame=28)
        _r = api.level_weapons_set('VE1', _w, {'missile': 500, 'gun': 50})
        assert _r['settings']['ammo']['missile'] == 80 and _r['settings']['ammo']['gun'] == 50, _r['settings']['ammo']
        assert any(a[0].lower() == 'flamethrower.vk' for a in _r['added'])
        assert api.level_weapons_set('VE1', dict(_w, gun=-1)).get('error')
        assert api.level_sun_set('VE1', {'diffuse': [1, 0, 0]})['settings']['sun']['diffuse'] == [1.0, 0.0, 0.0]
        api.level_revert('VE1', False)
        # "No sky" keeps the sky objects (another sky can be picked later); a level whose sky
        # objects an older version took out gets them back where the game has them
        from shstudio import vkstream as _vs
        _env = lambda q: _lm.ENV_PATH in (q.path or '').replace(chr(92), '/')    # noqa: E731
        assert api.level_sky_set('PAN2', '')['settings']['sky'] == ''
        assert any(_env(q) for q in _vs.split(api._p.read('PAN2/PAN2.PCK'))[0])
        for _a in ('PAN2/PAN2.PCK', 'PAN2/MPPAN2.PCK'):
            _pc, _tl = _vs.split(api._p.read(_a))
            api._p.write(_a, _vs.join([q for q in _pc if not _env(q)], _tl))
        assert api.level_sky_set('PAN2', 'mid_dusk.vk')['settings']['sky'] == 'mid_dusk.vk'
        assert not api.level_models('PAN2').get('error')
        api.level_sky_set('PAN2', None)
        assert api._p.read('PAN2/PAN2.PCK') == api._p.read('PAN2/PAN2.PCK', original=True)
        api.level_revert('PAN2', False)
        _st = api.level_settings('VE1')
        assert _st['music'] == _st['music_default'] and _st['sky'] == 'france_dawn.vk' and not _st['weapons_own']
        assert _st['sun'] == _st['sun_default']
        # the 15th mission (newslot): the patch matches the program and undoes cleanly; the
        # TEST folder reads Key West 1 until saved; switching it on gives a blank mission
        # (a start and two gates) and the level list a 15th entry; its sky follows Key West 1's
        from shstudio import newslot as _ns
        _e0 = api._p.read('SLUS_200.56', original=True)
        _e1 = _ns.patch(_e0, _e0, {'brief1': 'abc'}, 'x')
        assert _ns.get(_e1)['brief1'] == 'ABC' and _ns.restore(_e1, _e0) == _e0
        assert not api._p.list_dir('TEST')
        _m = api.mission_set(True)
        assert _m['made_blank'] and [l['code'] for l in api.state()['levels']][-1] == 'TEST'
        assert api._p.read('TEST/TEST.PCK') == api._p.read('KW1/KW1.PCK', original=True)
        _bl = objtxt.parse(api._p.read_text('TEST/OBJECTS.TXT')).blocks
        assert [b.kind for b in _bl] == ['StartPos', 'Waypoint', 'Waypoint'] and [b.get('Objective') for b in _bl[1:]] == ['0', '-1']
        assert api.level_load('TEST')['files']['ai'] == 'TEST/TEST.AI' and api.ai_lines('TEST')['required'] == ['ShTrackNode1']
        api.level_sky_set('KW1', 'dusk.vk')
        assert b'environments/dusk.vk' in api._p.read('TEST/TEST.PCK')
        api.level_revert('KW1', False)
        api._sync_mission_sky()
        assert api._p.read('TEST/TEST.PCK') == api._p.read('KW1/KW1.PCK', original=True)
        # more custom levels: own folders and stems, card order, shared slot settings, delete
        _a2 = api.custom_level_add('Second')
        assert _a2['code'] == 'T001' and [l['code'] for l in api.state()['levels']][-2:] == ['TEST', 'T001']
        assert 'T001.PCK' in api._p.list_dir('T001') and api._p.read('T001/T001.PCK') == api._p.read('KW1/KW1.PCK', original=True)
        assert api.level_load('T001')['files']['ai'] == 'T001/T001.AI' and api.ai_lines('T001')['required'] == ['ShTrackNode1']
        assert api.custom_level_get('T001')['number'] == '16' and api._slot('T001') == 'TEST'
        api.custom_level_set('T001', {'name1': 'two', 'brief1': 'b'})
        api.level_draw_set('T001', 2.0, None)
        assert api._draw_of('TEST')['dist'] == 2.0
        _eb = _ns.patch(_e0, _e0, variants=api._p.custom_levels())
        assert _ns.restore(_eb, _e0) == _e0 and rb'\TEST\TEST.PCK' in _eb
        assert api.custom_level_move('T001', -1)['levels'][0]['code'] == 'T001'
        _eb2 = _ns.patch(_e0, _e0, variants=api._p.custom_levels())
        assert rb'\T001\T001.PCK' in _eb2 and rb'\T001\MPT001.PCK' in _eb2
        _big = [dict(api._p.custom_levels()[0], folder=f'T{_k:03d}', **{_t: 'X' * 99 for _t in ('brief1', 'brief2', 'brief3', 'brief4', 'brief5')}) for _k in range(1, 30)]
        try:
            api._custom_check(_big); raise AssertionError('too many levels fit')
        except ValueError:
            pass
        _d = api.custom_level_delete('T001')
        assert _d['kept'] and os.path.isdir(_d['kept']) and [l['code'] for l in _d['levels']][-1] == 'TEST'
        api.level_draw_set('TEST', 1, 0)
        api.mission_set(False)
        assert [l['code'] for l in api.state()['levels']][-1] == 'MID'
        _g = api.ai_lines('PG1')
        assert _g['why']['ShTrackNode6'] == 'start positions'
        assert len(_g['segments']) == 12 and 'ShTrackNode12' in _g['required']
        _s = _g['segments'][1]
        _s['lanes'][0]['points'] = [[p[0] + 3, p[1], p[2]] for p in _s['lanes'][0]['points']]
        _s['changed'] = True
        _g2 = api.ai_save('PG1', _g['segments'])
        assert _g2['modded'] and abs(_g2['segments'][1]['lanes'][0]['points'][0][0] - _s['lanes'][0]['points'][0][0]) < 1e-3
        _ai1 = api._p.read('PG1/PG1.AI')
        api.ai_save('PG1', api.ai_lines('PG1')['segments'])              # unedited: unchanged
        assert api._p.read('PG1/PG1.AI') == _ai1
        # AI lines to Blender and back: unedited lines stay as they are; a line written as
        # loose edges listed backwards keeps its direction; a new curve becomes a segment
        import tempfile as _tf
        _cur = aifile.parse(api._p.read('PG1/PG1.AI'))
        _rq = aifile.required_names(_elf0, aifile.parse(api._p.read('PG1/PG1.AI', original=True)), 'PG1')
        _segs, _rep = aifile.from_obj(aifile.to_obj(_cur), _cur, _rq)
        assert not _rep['updated'] and not _rep['added'], _rep
        _ln = aifile.parse_obj_lines(aifile.to_obj(_cur))
        _P = [(x + 4, y, z) for x, y, z in _ln['ShTrackNode3']]
        _txt = 'o ShTrackNode3.001\n' + ''.join(f'v {x} {z} {-y}\n' for x, y, z in _P) + \
               ''.join(f'l {i + 1} {i + 2}\n' for i in reversed(range(len(_P) - 1)))
        _e = _ln['ShTrackNode11'][-1]
        _txt += 'o NewRoad\n' + ''.join(f'v {_e[0] + 2 * i} {_e[2]} {-_e[1]}\n' for i in range(40)) + \
                'l ' + ' '.join(str(len(_P) + 1 + i) for i in range(40)) + '\n'
        _segs, _rep = aifile.from_obj(_txt, _cur, _rq)
        assert _rep['updated'] == ['ShTrackNode3'] and len(_rep['added']) == 1, _rep
        _s3 = next(s for s in _segs if s['name'] == 'ShTrackNode3')['lanes'][0]['points']
        assert abs(_s3[0][0] - (_P[0][0])) < 0.01 and abs(_s3[0][1] - _P[0][1]) < 0.01
        assert aifile.parse(aifile.from_client(_cur, _segs, _rq))
        # a material without a texture line takes the image named like it
        from shstudio import objlevel as _ol
        _td = _tf.mkdtemp()
        __import__("PIL.Image").Image.new("RGB", (8, 8)).save(os.path.join(_td, "Grass.png"))
        open(os.path.join(_td, 'm.mtl'), 'w').write('newmtl Grass.001\nKd 1 1 1\n')
        open(os.path.join(_td, 'm.obj'), 'w').write('mtllib m.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl Grass.001\nf 1 2 3\n')
        _o, _m, _imgs, _miss = _ol.read_files(os.path.join(_td, "m.obj"))
        assert 'grass.png' in _imgs and not _miss
        # Reimport: a texture an earlier import made is the template, and its last pixel
        # bytes look like a short trailer (u32 5, 4 bytes, NUL): it must still clone
        _tp = _ol._templates(api._p.read('PG1/PG1.PCK', original=True))[(64, 64)]
        _black = __import__("PIL.Image").Image.new('RGBA', (64, 64), (0, 0, 0, 255))
        _q = _ol._clone_texture([], _tp, '../textures/obj_a.rgb', _black, 'PG1')
        _q.body = _q.body[:-9] + bytes([5, 0, 0, 0, 7, 0, 0, 0, 0])
        _ol._clone_texture([], _q, '../textures/obj_b.rgb', _black, 'PG1')
        # movies: a shipped PSS remuxed from its own streams keeps its pictures, sound and
        # the 16 KB pack layout; with ffmpeg, a generated clip encodes to a playable PSS
        from shstudio import pss as _pss
        _mv = api._p.read('MOVIES/SPY_PG1.PSS', original=True)
        _pk = _pss.packets(_mv)
        _es = b''.join(p for s, p, t in _pk if s == 0xe0)
        _pcm, _rate = _pss.audio_pcm(_mv)
        _re = _pss.mux(_es, _pcm, _rate)
        assert len(_re) % _pss.PACK == 4 and _re.endswith(b'\0\0\1\xb9')
        _i0, _i1 = _pss.info(_mv), _pss.info(_re)
        assert _i1['frames'] == _i0['frames'] and _i1['audio'] == _i0['audio'] and _pss.audio_pcm(_re)[0][:len(_pcm)] == _pcm
        assert [t[1] for t in _pss.picture_times(_es)][:4] == [5919, 14919, 8919, 11919]   # as Sony's tools time them
        _ff = _pss.find_ffmpeg()
        if _ff:
            import subprocess as _sp
            _clip = os.path.join(_td, 'clip.mp4')
            _sp.run([_ff, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=25', '-f', 'lavfi',
                     '-i', 'sine=frequency=440:sample_rate=44100', '-t', '2', '-pix_fmt', 'yuv420p', _clip], check=True)
            _new = _pss.info(_pss.encode(_clip, _ff))
            assert _new['width'] == 640 and _new['height'] == 480 and _new['rate_code'] == 5 and _new['frames'] == 60, _new
            assert _new['audio']['rate'] == 48000 and abs(_new['audio_bytes'] - 2 * 48000 * 4) < 20000, _new
            # the menu background (IPU): our frames decode (FFmpeg's ipu decoder) close to the source
            from shstudio import ipu as _ipu
            assert _ipu.info(api._p.read('MOVIES/MBACK.IPU', original=True))['flags'] == _ipu.FLAGS
            _ib = _ipu.encode(_clip, _ff, 320, 240, fps=10, q=4)
            _ip = os.path.join(_td, 't.ipu')
            open(_ip, 'wb').write(_ib)
            _dec = _sp.run([_ff, '-loglevel', 'quiet', '-f', 'ipu', '-i', _ip, '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
                           capture_output=True).stdout
            _src = _sp.run([_ff, '-loglevel', 'quiet', '-i', _clip, '-vf', 'fps=10', '-s', '320x240', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'],
                           capture_output=True).stdout
            _a = np.frombuffer(_dec, np.uint8).reshape(-1, 240, 320).astype(float)
            _b = np.frombuffer(_src, np.uint8).reshape(-1, 240, 320).astype(float)
            assert len(_a) == _ipu.info(_ib)['frames'] == 20, (len(_a), _ipu.info(_ib))
            assert max(np.abs(_a[i] - _b[i]).mean() for i in range(len(_a))) < 3
        # copied models come after the models they name: the 18-wheeler in Panama 2 after
        # PAN2's own boat_piece.vk (it used to be put in front: no load)
        from shstudio import vkstream as _vs, tables as _tb
        _bn = lambda p: (p.path or '').split('/')[-1].lower()
        api._ensure_ai_types('PAN2', False, {'NPC_18_Wheeler'})
        _ord = [_bn(p) for p in _vs.split(api._p.read('PAN2/PAN2D.PCK'))[0]]
        assert _ord.index('18_wheeler.vk') > _ord.index('boat_piece.vk'), (_ord.index('18_wheeler.vk'), _ord.index('boat_piece.vk'))
        # a library prop brings its debris model (<name>_pieces.vk), read before it
        _M = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [65.9, 90.0, 0.5, 1]]
        assert not api.prop_add('PG1', False, 'GE1', 'ger_lamp_post.vk', _M, False).get('error')
        _ord = [_bn(p) for p in _vs.split(api._p.read('PG1/PG1D.PCK'))[0]]
        assert 'ger_lamp_post_pieces.vk' in _ord and _ord.index('ger_lamp_post_pieces.vk') < _ord.index('ger_lamp_post.vk')
        # traffic rows the tool added follow what is placed (a deleted vehicle's pool goes)
        _d = api.level_load('KW1')
        _np = _d['files']['npc']
        _x = next(f[1] for b in _d['blocks'] if b['kind'] == 'StartPos' for f in b['fields'] if f[0] == 'XYZ')
        _tr = {'kind': 'AI', 'index': -1, 'fields': [['Type', 'NPC_18_Wheeler'], ['XYZ', _x], ['HPR', '0 0 0'], ['Speed', '20'], ['Enabled', '1']]}
        api.level_save('KW1', False, _d['blocks'] + [_tr], _d['npc'])
        assert any(r['type'] == 'NPC_18_Wheeler' for r in _tb.parse_npc(api._p.read_text(_np)))
        _d = api.level_load('KW1')
        api.level_save('KW1', False, [b for b in _d['blocks'] if ['Type', 'NPC_18_Wheeler'] not in b['fields']], _d['npc'])
        assert not any(r['type'] == 'NPC_18_Wheeler' for r in _tb.parse_npc(api._p.read_text(_np)))
        # objects are written in the order the game reads them: a target's Objective before
        # Enabled, its TrigXYZ after (every shipped block already is)
        from shstudio import objtxt as _ot
        _f = _ot.game_order('Target', [['Type', 'X'], ['XYZ', '1 2 3'], ['TrigXYZ', '4 5 6'], ['Enabled', '1'],
                                       ['HPR', '0 0 0'], ['Objective', '7']])
        assert [k for k, v in _f] == ['Type', 'XYZ', 'HPR', 'Objective', 'Enabled', 'TrigXYZ'], _f
        # objectives per level: every level lists its own objectives in game order (the game's
        # counts), the patch builds for a level and the 15th mission, a level's own list
        # unchanged is no change, and too many is refused
        from shstudio import objectives as _ob, newslot as _ns
        _elf = api._p.read('SLUS_200.56', original=True)
        _cnt = {'PG1': 7, 'PG2': 7, 'GE2': 5, 'FR2': 6}
        for _c, _n in LEVELS:
            assert len(_ob.own_list(_c)) == _cnt.get(_c, 4), _c
            assert all(_ob.text_of(_elf, k) for k in _ob.own_list(_c))
        assert _ob.text_of(_elf, 'dragonfly') == 'DESTROY "DRAGONFLY" HELICOPTER'
        assert _ob.patch(_elf, _elf, {'GE1': _ob.default_rows('GE1')}) == _elf
        _rows = [{'key': 'satcoms', 'order': 1}, {'key': 'barrels', 'order': 2}, {'key': 'custom_gate', 'order': 3, 'id': 60}]
        _p2 = _ob.patch(_elf, _elf, {'GE1': _rows, 'TEST': _rows}, _ns._build(_elf, {}, '')[1])
        assert _p2 != _elf and len(_p2) == len(_elf)
        _R = _ob._records('GE1', _ob.normalize('GE1', _rows), None)
        assert _R['map'][2] == 0 and _R['map'][0] == 0xff and [s for s, _ in _R['table']] == [1, 2]
        try:
            _ob.normalize('GE1', [{'key': 'escape', 'order': 1}])
            raise AssertionError('a scripted objective of another level was taken')
        except ValueError:
            pass
        _r = api.objectives_set('KW1', [{'key': 'control_towers', 'order': 1}, {'key': 'scuds', 'order': 2, 'id': 10, 'need': 2}])
        assert _r['customized'] and not _r['warnings'] and len([x for x in _r['rows'] if x['enabled']]) == 2
        assert api.objectives_set('KW1', [{'key': 'control_towers', 'order': 1}, {'key': 'scuds', 'order': 2, 'id': 25}])['warnings']
        assert not api.objectives_set('KW1', _ob.default_rows('KW1'))['customized']
        assert api.objectives_set('KW1', [{'key': 'custom_destroy', 'order': k} for k in range(9)]).get('error')
        # a level's own objective renamed: the game's list with one new name is customized
        _ren = [dict(x, text='take the towers') if x['key'] == 'control_towers' else x for x in _ob.default_rows('KW1')]
        _r = api.objectives_set('KW1', _ren)
        assert _r['customized'] and next(x for x in _r['rows'] if x['key'] == 'control_towers')['my_text'] == 'TAKE THE TOWERS'
        assert _ob._records('KW1', _ob.normalize('KW1', _ren), None)['texts'][0] == ('str', 'TAKE THE TOWERS')
        api.objectives_set('KW1', None)
        # targets / SatComs: every target type with a model on the disc can be picked; the
        # chopper's own texture sequence travels inside its model (no MissingSequence)
        assert 'IES_chopper_turb' in api._all_types()['Target'] and 'Red_Bouy' not in api._all_types()['Target']
        _kd, _pd = api._p.read('KW2/KW2D.PCK', original=True), api._p.read('PAN2/PAN2D.PCK', original=True)
        assert aitypes.import_type(_pd, api._p.read('PAN2/PAN2.PCK', original=True), _kd,
                                   api._p.read('KW2/KW2.PCK', original=True), 'IES_chopper_gate.vk')[2]
        # IES_chopper_turbo.vk names its textures by other paths than PG1 2-player stores them
        # under ('../../../vehicles/civilians/IES_chopper.rgb' vs 'IES_chopper.rgb'): matched by
        # file name, both come along (PAN2 crashed in vkPS2Shader::read without them)
        _pt = api._p.read('PAN2/PAN2.PCK', original=True)
        _nd, _nt, _cop = aitypes.import_type(_pd, _pt, api._p.read('PG1/MPPG1D.PCK', original=True),
                                             api._p.read('PG1/MPPG1.PCK', original=True), 'IES_chopper_turbo.vk')
        _tn = {(p.name or '').replace(chr(92), '/').split('/')[-1].lower() for p in vkstream.split(_nt)[0] if p.cls == 'vkDMATexture'}
        assert _cop and {'ies_chopper.rgb', 'ies_chopper_gate.rgb', 'turbo_gate1.rgb'} <= _tn, _cop
        # a level that already got the model (from 1.21.1 or older) gets the textures on its next save
        _nd2, _nt2, _cop2 = aitypes.import_type(_nd, _pt, api._p.read('PG1/MPPG1D.PCK', original=True),
                                                api._p.read('PG1/MPPG1.PCK', original=True), 'IES_chopper_turbo.vk')
        assert not _cop2 and len(_nt2) == len(_nt)
        assert aitypes.import_type(_nd, _nt, api._p.read('PG1/MPPG1D.PCK', original=True),
                                   api._p.read('PG1/MPPG1.PCK', original=True), 'IES_chopper_turbo.vk')[1] is _nt
        assert ('SatCom', 'sat_comm.vk') in api._models_for_blocks([objtxt.Block('SatCom', 0)])
        # Voice gates: Type = the program's speech line id (48 = the one most levels use)
        _vn = api._voice_names()
        assert len(_vn) == 69 and _vn[48] == 'Rendezvous - approaching rendezvous location' and _vn[50].startswith('Road Blocks'), _vn[:3]
        # the IES choppers in any level (chopperfix.py): the patch fits its cave, hooks the two
        # sites, and is built in only when a level places one; the gate chopper brings its rotor
        # animation along
        from shstudio import chopperfix as _cf
        _oe = api._p.read('SLUS_200.56', original=True)
        _pe = _cf.patch(_oe, _oe)
        _cc, _cl = _cf._code()
        assert len(_cc) <= _cf.CAVE_SIZE and struct.unpack_from('<I', _pe, _cf.INIT_SITE - 0xFF000)[0] == (2 << 26) | (_cl['init'] >> 2)
        assert struct.unpack_from('<2I', _pe, _cf.OC_SITE - 0xFF000) == ((2 << 26) | (_cl['oc'] >> 2), 0)
        # the drive-through sound: the wave name is where INIT loads it from, OC plays it
        assert _oe[_cf.TURBO_WAVE - 0xFF000:][:22] == b'FX_AMB_Invisible2.vag\0'
        assert (3 << 26) | (_cf.CREATE_FX >> 2) in struct.unpack_from(f'<{len(_cc) // 4}I', _cc)
        # stealth gates: the ShLevel::update hook, a time table matched by position
        assert struct.unpack_from('<2I', _pe, _cf.UPD_SITE - 0xFF000) == ((2 << 26) | (_cl['upd'] >> 2), 0)
        _cc2, _cl2 = _cf._code(_cf.stealth_table([(1.0, 2.0, 30), (0, 0, 'x'), (5, 5, 0.1)]))
        assert struct.unpack_from('<I3f', _cc2, _cl2['tbl_n'] - _cf.CAVE) == (1, 1.0, 2.0, 30.0)
        assert _cf.CAVE + len(_cc2) <= _cf.DEBUG_AT
        # the pre-mission camera: every level's flyover reads as shots and writes back moving
        # the same way; edited shots come back as written
        from shstudio import introcam as _ic
        _aid = api._p.read(api._p.level_files('GE1', False)['ai'], original=True)
        _sh = _ic.read(_aid)['shots']
        _e0, _k0, _ = _ic.read_blocks(_aid)
        _e1, _k1, _ = _ic.read_blocks(_ic.write(_aid, _sh))
        for _t in (0.5, 3.0, 6.0, 10.0, 16.5):
            assert np.linalg.norm(_ic.line_pos(_e0['line'], _ic.dist_at(_e0, _t)) - _ic.line_pos(_e1['line'], _ic.dist_at(_e1, _t))) < 5, _t
        _new = [{'duration': 3, 'eye': [[0, 0, 50], [10, 0, 50]], 'look': [[0, 100, 0], [0, 100, 0]]},
                {'duration': 2, 'eye': [[50, 50, 60], [60, 60, 60], [70, 50, 60]], 'look': [[0, 0, 0], [5, 5, 0]]}]
        _rr = _ic.read(_ic.write(_aid, _new))
        assert [round(s['duration'], 2) for s in _rr['shots']] == [3.0, 2.0] and abs(_rr['length'] - (1 / 30 + 5.0002)) < 1e-3
        assert np.allclose(_rr['shots'][1]['eye'][0], [50, 50, 60], atol=0.01) and np.allclose(_rr['shots'][0]['eye'][-1], [10, 0, 50], atol=0.01)
        try:
            _ic.write(_aid, [{'duration': 3, 'eye': [[0, 0, 0]], 'look': [[0, 0, 0]]}])
            raise AssertionError('a camera on its own target was accepted')
        except ValueError:
            pass
        # Export to Unity: meshes, scene description and the builder script are written
        from shstudio import unityexport as _ue
        _uo = tempfile.mkdtemp()
        _ur = _ue.export(api, 'GE1', False, _uo, 'HDRP')
        _uj = json.load(open(os.path.join(_uo, 'Satcom', 'Levels', 'GE1', 'GE1.satcom.json'), encoding='utf-8'))
        assert _ur['counts']['surfaces'] > 10 and _uj['pipeline'] == 'HDRP' and any(o['tag'] == 'StartPos' for o in _uj['objects'])
        assert os.path.isfile(os.path.join(_uo, 'Satcom', 'Editor', 'SatcomSceneBuilder.cs'))
        assert all(isinstance(v, (int, float)) for ln in _uj['ai_lines'] for v in ln['points'])
        _q = _ue.unity_rot(_ue.hpr_matrix([90, 0, 0]))        # heading 90 = a quarter turn about Unity's -Y
        assert np.allclose(_q, [0, -math.sqrt(0.5), 0, math.sqrt(0.5)], atol=1e-5), _q
        shutil.rmtree(_uo, ignore_errors=True)
        assert _cf.needed(['Target 3 {\n  Type IES_chopper_turb\n']) and not _cf.needed(['Target 3 {\n  Type Yellow_Bouy\n'])
        _ldg = api.level_load('PAN2')
        api.level_save('PAN2', False, _ldg['blocks'] + [{'kind': 'Target', 'index': -1, 'fields': [['Type', 'IES_chopper_gate'],
                       ['XYZ', '0 0 0'], ['HPR', '0 0 0'], ['Objective', '150'], ['Enabled', '1']]}], _ldg['npc'])
        assert b'attack_helicopter.vkanim' in api._p.read('PAN2/PAN2D.PCK')
        for _f in ('PAN2/OBJECTS2.TXT', 'PAN2/NPC2.TXT'):
            api._p.write(_f, api._p.read(_f, original=True))
        for _f in ('PAN2/PAN2D.PCK', 'PAN2/PAN2.PCK'):
            api._store_archive(_f, api._p.read(_f, original=True))
        # models whose shader texture is a texture sequence (the IES choppers' gates) or that
        # start with a vkAnimationNode are read whole
        for _arc, _mn, _np in (('KW2/KW2D.PCK', 'IES_chopper_gate.vk', 10), ('PG1/MPPG1D.PCK', 'IES_chopper_turbo.vk', 4)):
            _dm = api._p.read(_arc, original=True)
            _rm = models.read_model(_dm, models.models_in(_dm)[_mn])
            assert len(_rm['parts']) == _np and all(_q['tex'] for _q in _rm['parts']), (_mn, len(_rm['parts']))
        # the sun on the scenery: lit faces face against its direction (the shipped levels'
        # baked colours follow that sign); lighting a level twice gives the same bytes
        from shstudio import levelmods as _lm
        _sun = _lm.sun_get(api._p.read('PG1/PG1D.PCK', original=True))
        _up, _down = leveledit.sun_colours([[0, 0, 1], [0, 0, -1]], _sun)
        assert _up.sum() > _down.sum() and tuple(_down) == tuple(round(a * leveledit.SUN_SCALE) for a in _sun['ambient'])
        _le = leveledit.LevelEdit(api._p.read('PG1/PG1.PCK', original=True))
        _l1 = _le.sun_light(_sun)
        assert _l1 != api._p.read('PG1/PG1.PCK', original=True) and leveledit.LevelEdit(_l1).sun_light(_sun) == _l1
        # waterfalls scroll their texture (vkPS2Shader rates), read for the 3D view
        _e2 = api._p.read('EN2/EN2D.PCK', original=True)
        _ob = models.models_in(_e2)['aqua_wf4.vk']
        assert models.uv_scroll(_e2[_ob.start:_ob.end]) == {'waterfall05_overlay01.rgb': (0.0, 0.7, 0.0)}
        # HUD on wide screens: the game's layout is unchanged; a piece moved to the other side
        # keeps to the edge it is nearest (Auto), or to the one chosen
        from shstudio import hud as _hud, widescreen as _ws
        _s = _ws.squeeze('32:9')
        assert _hud._squeezed({}, _s) == {'left': [-533, 0], 'right': [533, 0]}
        _sq = _hud._squeezed({'speed': [-440, 230]}, _s)
        assert _sq['speed'][0] == -440 + round(2 * (320 - 320 / _s)) and _hud.edge_of('speed', {'speed': [-440, 230]}) == 'left'
        assert _hud._squeezed({'speed': [-440, 230]}, _s, {'speed': 'right'})['speed'] == [-440, 230]
        assert _hud.patch(api._p.read('SLUS_200.56', original=True), api._p.read('SLUS_200.56', original=True),
                          {'speed': [-440, 230]}, _s, {'speed': 'centre'})
        # a model's textures may be 512: one level of 256 KB (the game draws no bigger one)
        from shstudio import objlevel as _ol2
        _t512 = _ol2._templates(api._p.read('PG1/PG1.PCK', original=True), 512)[(512, 512)]
        _tb = vkstream.join([_t512], None)
        _tt = texture.parse(_tb, next(o for o in vk.objects(_tb) if o.cls == 'vkDMATexture'), end=len(_tb))
        assert (_tt.w, _tt.h, _tt.nlevels, _tt.levels[0][3]) == (512, 512, 1, 512 * 512)
        assert (1024, 1024) not in _ol2._templates(api._p.read('PG1/PG1.PCK', original=True), 1024)
        # AI lines: a segment the game needs can go when its name moves to the nearest one
        from shstudio import aifile as _af
        _ai0 = _af.parse(api._p.read('PAN2/PAN2.AI', original=True))
        _rd = api.ai_delete('PAN2', ['ShTrackNode19'], True)
        _ai1 = _af.parse(api._p.read('PAN2/PAN2.AI'))
        _nm = [x['name'] for x in _ai1['segments']]
        assert _rd['handed'] and 'ShTrackNode19' in _nm and _rd['handed'][0][1] not in _nm and len(_nm) == len(_ai0['segments']) - 1
        assert all(n in _nm for v in _ai1['links'].values() for n in v)
        api._p.write('PAN2/PAN2.AI', api._p.read('PAN2/PAN2.AI', original=True))
        # Purge: an enemy, a target and a prop copied in, then deleted: everything they
        # brought goes again (the archives come back to the shipped ones); the game's never
        _p0 = api.level_purge('PAN2')                            # an earlier test's leftovers (an 18-wheeler), never placed
        assert all(m not in _p0['models'] for m in ('interceptor2.vk', 'pan2_ext.vk')), _p0
        for _f in ('PAN2/PAN2D.PCK', 'PAN2/PAN2.PCK'):
            api._store_archive(_f, api._p.read(_f, original=True))
        _p0 = api.level_purge('PAN2'); _p1 = api.level_purge('PG1')
        assert _p0['models'] == [] and _p1['textures'] == [], (_p0, _p1, api._p.modded_files())
        _ld = api.level_load('PAN2')
        _sx, _sy, _sz = map(float, next(f[1] for b in _ld['blocks'] if b['kind'] == 'StartPos' for f in b['fields'] if f[0] == 'XYZ').split())
        _add = [{'kind': 'Target', 'index': -1, 'fields': [['Type', 'IES_chopper_turb'], ['XYZ', f'{_sx} {_sy + 50} {_sz}'], ['Enabled', '1']]},
                {'kind': 'AI', 'index': -1, 'fields': [['Type', 'Road_Lord'], ['XYZ', f'{_sx} {_sy + 80} {_sz}'], ['HPR', '0 0 0'], ['Enabled', '1']]}]
        api.level_save('PAN2', False, _ld['blocks'] + _add, _ld['npc'])
        _pr = api.prop_add('PAN2', False, 'EN2', 'aqua_wf4.vk', [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [_sx, _sy + 30, _sz, 1]])
        assert api.level_purge('PAN2')['models'] == []          # all in use
        api.level_save('PAN2', False, _ld['blocks'], _ld['npc'])
        api.prop_delete_many('PAN2', False, [_pr['moff']])
        _pu = api.level_purge('PAN2', False, True)
        assert 'road_lord.vk' in _pu['models'] and 'ies_chopper_turbo.vkanim' in _pu['models'] and 'aqua_wf4.vk' in _pu['models'], _pu
        assert api._p.read('PAN2/PAN2D.PCK') == api._p.read('PAN2/PAN2D.PCK', original=True)
        assert api._p.read('PAN2/PAN2.PCK') == api._p.read('PAN2/PAN2.PCK', original=True)
        for _f in ('PAN2/OBJECTS2.TXT', 'PAN2/NPC2.TXT'):
            api._p.write(_f, api._p.read(_f, original=True))
        # memory estimate (membudget.py) close to the measured levels
        from shstudio import membudget as _mb
        _rd = lambda f: api._p.read(f, original=True)
        _m = _mb.estimate(_rd('GE1/GE1.PCK'), _rd('GE1/GE1D.PCK'), None, tables.parse_npc(api._p.read_text('GE1/NPC.TXT', original=True)))
        assert abs(_m['used'] - (13_480_076 + 8_665_464)) < 400_000 and _m['state'] == 'ok'
        assert api.level_memory('PAN2')['budget'] == _mb.BUDGET_32
        # widescreen: the 1/aspect word, the cave and the hooks; HUD pods out to the edges
        from shstudio import widescreen as _ws, levelstart as _ls, upgrade as _up, hud as _hud
        _e = _ws.patch(_orig0 := api._p.read('SLUS_200.56', original=True), _orig0, '16:9')
        assert _ws._word(_e, _ws.PAR_SITE) == 0x3c013f10 and _ws._word(_e, _ws.HUDDRAW_SITE) >> 26 == 2
        assert _ws.patch(_orig0, _orig0, '') is _orig0
        assert _hud._squeezed({}, _ws.squeeze('32:9')) == {'left': [-533, 0], 'right': [533, 0]}
        # time limits / starting weapons: the table, both hooks
        _e = _ls.patch(_orig0, _orig0, {'GE1': 100}, {'GE1': [1, 0]})
        assert struct.unpack_from('<f', _e, hitpoints.v2o(_e, _ls.TAB + 4 * 2))[0] == 100.0
        assert _ls._word(_e, _ls.TIME_SITE) == _ls._jal(_ls.TIMEHOOK) and _ls._word(_e, _ls.WSEL_SITE) == _ls._jal(_ls.WSEL)
        assert _e[hitpoints.v2o(_e, _ls.SEL) + 2] == 1
        # upgrade captions: every table points at its caption (new or the game's)
        _e = _up.patch(_orig0, _orig0, {'PG1': 'bigger guns'}, {'GE1'})
        def _cap(c):
            o = hitpoints.v2o(_e, _up._word(_e, _up.LEVELS[c][0]))
            return _e[o:_e.index(b'\0', o)].decode()
        assert _cap('PG1') == 'BIGGER GUNS' and _cap('VE2') == 'TURBO RECHARGE X 2' and _cap('KW2') == 'RAIL GUN'
        # HUD scale / rotate (hud.slots_for + hud2d): a turned pod gives strips + the bigger
        # HUD packets; a scale-only piece does not; widescreen alone uses the same hooks
        from shstudio import hud2d as _h2
        assert _hud.slots_for({'health': [5, 0]}) == {}
        _sl = _hud.slots_for({'left': [0, 0, 1, 1, 15], 'speed': [0, 0, 1.5, 1.5, 0]})
        assert _sl['lpod'][8] == 1 and _sl['health'][8] == 1 and _sl['speed'][8] == 0 and _sl['speed'][6] == 1.5
        _e = _ws.patch(_orig0, _orig0, '', _sl)
        assert _h2._word(_e, 0x2c6d7c) == _h2._j(3, _h2.build(1.0, _sl)[1].labels['ALLOC'])
        assert _ws._word(_e, _ws.PAR_SITE) == _ws.PAR_ORIG
        _e = _ws.patch(_orig0, _orig0, '21:9', _hud.slots_for({'speed': [0, 0, 1.2, 1.2, 0]}))
        assert _h2._word(_e, 0x2c6d7c) == 0x0c0a0cd2 and _ws._word(_e, 0x2c6fa4) >> 26 == 2
        # HUD layout: stock = untouched program; offsets land in the right words
        from shstudio import hud as _hud
        _orig = api._p.read('SLUS_200.56', original=True)
        _hud.check(_orig)
        assert _hud.patch(_orig, _orig, {}) is _orig
        _e = _hud.patch(_orig, _orig, {'left': [0, 250], 'speed': [-30, 20], 'mirror': [301, 0]})
        _w = lambda b, va: _hud._word(b, va)
        assert _hud._imm(_w(_e, 0x139a1c)) == 104 - 30 and _hud._imm(_w(_e, 0x13842c)) == 104 - 30   # both copies
        assert _hud._imm(_w(_e, 0x137920)) == 383 - 20                                             # text y goes up
        assert _hud.normalize({'mirror': [301, 0]})['mirror'][0] == _hud.lui_float(501) - 200
        _same = _hud.block_words(**{k: v for k, v in _hud.STOCK.items()})
        assert len(_same) == _hud.BLOCK_WORDS
        assert api.hud_set({'turbo': [5, 5]})['layout'] == {'turbo': [5, 5]}
        assert api.hud_get()['pictures'] and api.hud_set(None)['layout'] == {}
        # draw distance / sky turn per level: the patch builds, alone and with the debug mod
        # (which then only toggles); nothing set = no change
        from shstudio import leveldraw as _ld, debugmod as _dm
        assert _ld.patch(_elf, _elf, {'PG1': {'dist': 1, 'sky_rot': 0}}) == _elf
        _pd = _ld.patch(_elf, _elf, {'PG1': {'dist': 3, 'sky_rot': 180}, 'TEST': {'dist': 9}}, _dm.dd_on_address())
        assert _pd != _elf and _dm.patch(_pd, external_dd=True) != _pd
        assert _ld.normalize({'PG1': {'dist': 9, 'sky_rot': 370}}) == {'PG1': {'dist': 5.0, 'sky_rot': 10}}
        assert api.level_draw_set('GE1', 2.5, 45)['draw'] == {'dist': 2.5, 'sky_rot': 45}
        assert api.level_settings('GE1')['draw']['dist'] == 2.5
        api.level_revert('GE1', False)
        assert api.level_settings('GE1')['draw'] == {'dist': 1.0, 'sky_rot': 0}
        # prefabs
        _n0 = len(api.prefab_list()['prefabs'])
        assert api.prefab_save('T pf', [{'type': 'object', 'kind': 'AI', 'fields': []}, {'type': 'prop', 'code': 'PG1', 'model': 'x', 'm': []}])['ok']
        assert api.prefab_save('T pf', [{'type': 'object'}]).get('error')
        assert len(api.prefab_delete('T pf')['prefabs']) == _n0
        # ISO backups: the newest 5 kept, a restore swaps one back
        import tempfile as _tf
        _keep = api._p.settings['out_iso']
        with _tf.TemporaryDirectory() as _td:
            api._p.settings['out_iso'] = os.path.join(_td, 'out.iso')
            for _k in range(7):
                open(api._p.settings['out_iso'], 'w').write(str(_k))
                os.utime(api._p.settings['out_iso'], (1e9 + _k * 100, 1e9 + _k * 100))
                api._p.backup_output()
            _b = api.iso_backups()['backups']
            assert len(_b) == 5 and open(_b[0]['path']).read() == '6' and open(_b[-1]['path']).read() == '2'
            open(api._p.settings['out_iso'], 'w').write('cur')
            _r = api.iso_backup_restore(_b[2]['path'])
            assert open(api._p.settings['out_iso']).read() == '4' and len(_r['backups']) == 5, _r
            api._p.settings['out_iso'] = _keep
        # mod files: save, change, load back (machine settings stay; a backup is made)
        from shstudio import modfile as _mf, water as _wt
        with _tf.TemporaryDirectory() as _td:
            from shstudio.project import Project as _Pr
            _pp = _Pr(os.path.join(_td, 'ws'))
            _pp.set('iso', api._p.settings['iso'])
            os.makedirs(os.path.join(_pp.mods, 'PG1'))
            open(os.path.join(_pp.mods, 'PG1', 'OBJECTS.TXT'), 'w').write('A')
            _pp.set('objectives', {'PG1': [1]})
            _f = os.path.join(_td, 'm.satmod')
            assert _mf.save(_pp, _f, 'Test') == 1
            open(os.path.join(_pp.mods, 'PG1', 'OBJECTS.TXT'), 'w').write('B')
            open(os.path.join(_pp.mods, 'X.TXT'), 'w').write('x')
            _pp.set('objectives', {})
            _meta, _bk = _mf.load(_pp, _f)
            assert _meta['name'] == 'Test' and _bk and os.path.isfile(_bk)
            assert _pp.modded_files() == ['PG1/OBJECTS.TXT'] and open(os.path.join(_pp.mods, 'PG1', 'OBJECTS.TXT')).read() == 'A'
            assert _pp.settings['objectives'] == {'PG1': [1]} and _pp.settings['iso'] == api._p.settings['iso']
        # water: a grown grid keeps its cells where they were (origin moved back)
        _wd = api._p.read('PAN2/PAN2.WTR', original=True)
        _w0 = _wt.parse(_wd)[0]
        _M = list(_w0['m'])
        for _k in range(3):
            _M[12 + _k] -= (3 * _M[_k] + 2 * _M[4 + _k]) * 16
        _mk = np.zeros((_w0['H'] + 2, _w0['W'] + 3), np.uint8); _mk[2:, 3:] = _w0['mask']
        _w1 = _wt.parse(_wt.set_body(_wd, 0, _w0['W'] + 3, _w0['H'] + 2, _M, _mk))
        assert (_w1[0]['W'], _w1[0]['H']) == (_w0['W'] + 3, _w0['H'] + 2) and (_w1[0]['mask'][2:, 3:] == _w0['mask']).all()
        assert [(w['W'], w['H']) for w in _w1[1:]] == [(w['W'], w['H']) for w in _wt.parse(_wd)[1:]]
        for _of in ('PG1/OBJECTS.TXT', 'GE1/OBJECTS.TXT', 'EN2/OBJECTS2.TXT'):
            for _b in _ot.parse(api._p.read_text(_of, original=True)).blocks:
                assert _ot.game_order(_b.kind, _b.fields) == _b.fields, (_of, _b.kind, _b.fields)
        # textures the game keeps in many archives are found everywhere (the Interceptor's in
        # MENU.PCK and every level that uses it; a sky in both archives of its levels)
        _items = api.tex_list('GE1/GE1.PCK')['items']
        _c = api.tex_copies('GE1/GE1.PCK', next(x['i'] for x in _items if x['name'].lower() == 'interceptor_all.rgb'))
        assert len(_c['copies']) >= 13 and any(x['arc'] == 'DATA/MENU.PCK' for x in _c['copies']), _c
        # snapping onto an AI line: on the line, facing along it
        _s = api.ai_snap('PG1', 70, 120, 0)
        assert _s['segment'].startswith('ShTrackNode') and _s['distance'] > 0
        assert api.ai_snap('PG1', *_s['xyz'])['distance'] < 0.01
        # a 1.6.x/1.7.x table converts: legacy SWITCH bit -> spy car, then the vehicle
        assert playercar._legacy_stages(playercar.LEGACY_SWITCH) == (0 | 1 << 2 | 1 << 4)
        assert len(_blob) == debugmod.CAVE_SIZE and debugmod.CAVE <= _fr < _nc < debugmod.DATA
    print(f"tests passed ({n} files round-tripped, {len(ts)} menu textures, {nworld} level geometries, {nsnd} sounds, {nanim} animations)")


if __name__ == '__main__':
    main()
