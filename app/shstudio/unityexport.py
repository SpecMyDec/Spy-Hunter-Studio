"""Export to Unity: the opened level as a folder to drop into a Unity project's Assets.

Unity is not needed to write it, so the scene is not written as a .unity file (its YAML needs
Unity's own asset ids). Instead the folder holds the level's data and a small editor script;
when Unity imports the folder the script builds the scene (meshes, materials for URP or HDRP,
splines, triggers, audio sources, particle systems) and saves it as <level>.unity.

    Satcom/
      Editor/SatcomSceneBuilder.cs, Satcom.Editor.asmdef     (shared by every exported level)
      Runtime/SatcomObject.cs, SatcomUVScroll.cs, Satcom.Runtime.asmdef
      Levels/<LEVEL>/<LEVEL>.satcom.json                       (what the scene holds)
      Levels/<LEVEL>/Textures/*.png, Audio/*.wav
      Levels/<LEVEL>/Data~/*.bin                               (mesh data; Unity skips '~' folders)

Coordinates: the game is Z up; Unity is Y up and left-handed, so (x, y, z) -> (x, z, y) (a
mirror, which keeps the level the right way round when viewed) and every triangle is turned
over to keep its front side. Rotations: R' = S R S with S that swap.

Mesh .bin: 'SCM1', u32 vertex count, u32 submesh count, u32 flags (1 colours, 2 normals),
f32 xyz * n, f32 uv * n, [u8 rgba * n], [f32 normal * n], then per submesh u32 index count +
u32 indices."""
import base64
import json
import math
import os
import re
import shutil
import struct

import numpy as np

from . import objtxt, texture, typemodels, unitycs

S3 = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, 1.0, 0]])
PIPELINES = ('URP', 'HDRP')


def _u(p):
    """A game point -> Unity."""
    return [round(float(p[0]), 4), round(float(p[2]), 4), round(float(p[1]), 4)]


def _quat(R):
    """Rotation matrix (column vectors) -> Unity quaternion [x, y, z, w]."""
    m = R
    t = m[0, 0] + m[1, 1] + m[2, 2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    return [round(float(v), 6) for v in (x, y, z, w)]


def hpr_matrix(hpr):
    """The game's heading/pitch/roll in degrees -> rotation (column vectors, game axes), as
    the 3D view turns objects (three.js Euler p, r, h in 'ZXY' order)."""
    h, p, r = (math.radians(float(v or 0)) for v in (list(hpr) + [0, 0, 0])[:3])
    cz, sz, cx, sx, cy, sy = math.cos(h), math.sin(h), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    return Rz @ Rx @ Ry


def unity_rot(R):
    return _quat(S3 @ R @ S3)


def trs_from_rows(m):
    """A prop's row-vector 4x4 (p' = p M) -> Unity position, rotation, scale."""
    M = np.asarray(m, np.float64).reshape(4, 4)
    L = S3 @ M[:3, :3].T @ S3
    sc = np.linalg.norm(L, axis=0)
    sc = np.where(sc < 1e-9, 1.0, sc)
    R = L / sc
    if np.linalg.det(R) < 0:
        sc[0] = -sc[0]
        R[:, 0] = -R[:, 0]
    return _u(M[3, :3]), _quat(R), [round(float(v), 5) for v in sc]


def _mesh_bin(pos, uv, subs, col=None, nrm=None):
    """pos/uv/col/nrm already in Unity space; subs = [triangle index arrays (already turned)]."""
    n = len(pos)
    flags = (1 if col is not None else 0) | (2 if nrm is not None else 0)
    out = [b'SCM1', struct.pack('<3I', n, len(subs), flags),
           np.ascontiguousarray(pos, '<f4').tobytes(), np.ascontiguousarray(uv, '<f4').tobytes()]
    if col is not None:
        out.append(np.ascontiguousarray(col, np.uint8).tobytes())
    if nrm is not None:
        out.append(np.ascontiguousarray(nrm, '<f4').tobytes())
    for ix in subs:
        ix = np.ascontiguousarray(ix, '<u4')
        out += [struct.pack('<I', len(ix)), ix.tobytes()]
    return b''.join(out)


def _turn(idx):
    """Triangles turned over (the axis swap mirrors them)."""
    a = np.asarray(idx, np.uint32).reshape(-1, 3)
    return a[:, ::-1].ravel()


def _fields(b):
    return [[k, v] for k, v in b.fields]


def _xyz(b, key):
    try:
        v = b.get(key)
        return [float(x) for x in v.split()][:3] if v else None
    except ValueError:
        return None


def _gate_box(l, r, height=10.0, depth=1.0):
    """A trigger box standing on the line from LeftXYZ to RightXYZ (game points) -> centre,
    rotation, size in Unity."""
    L, R = np.array(l, float), np.array(r, float)
    mid = (L + R) / 2
    d = R - L
    span = float(np.hypot(d[0], d[1])) or 1.0
    yaw = math.atan2(d[1], d[0])                        # the line's heading in the game's ground plane
    rot = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1]])
    centre = mid + np.array([0, 0, height / 2])
    return _u(centre), unity_rot(rot), [round(span, 4), round(height, 4), round(depth, 4)]


PFX_PRESETS = (('explo', 'explosion'), ('mortar', 'explosion'), ('fire', 'fire'), ('flame', 'fire'), ('smoke', 'smoke'),
               ('splash', 'water'), ('water', 'water'), ('spray', 'water'), ('wake', 'water'), ('spark', 'sparks'),
               ('dust', 'smoke'), ('steam', 'smoke'))


def pfx_preset(t):
    t = (t or '').lower()
    return next((p for k, p in PFX_PRESETS if k in t), 'generic')


COMP_DEFAULTS = {'type': '', 'size': [1, 1, 1], 'trigger': False, 'radius': 1.0, 'clip': '', 'volume': 1.0, 'pitch': 1.0,
                 'spatial': 1.0, 'maxDistance': 100.0, 'preset': '', 'reverb': 0, 'scale': 1.0}


def _norm(o):
    """A scene object in the shape Unity's JsonUtility reads (no nested arrays, every field
    present: a missing int would read as 0, not 'none')."""
    f = o.get('fields') or []
    comps = []
    for c in o.get('components') or []:
        c = dict(c)
        if c.get('type') == 'reverb':
            c['reverb'] = int(c.pop('preset', 0))
        comps.append({k: (c.get(k) if c.get(k) is not None else v) for k, v in COMP_DEFAULTS.items()})
    return {'name': o.get('name', ''), 'parent': o.get('parent', ''), 'kind': o.get('kind', ''),
            'tag': o.get('tag', ''), 'pos': o.get('pos') or [0, 0, 0], 'rot': o.get('rot') or [0, 0, 0, 1],
            'scale': o.get('scale') or [1, 1, 1], 'mesh': o.get('mesh', -1), 'models': o.get('models') or [],
            'isStatic': bool(o.get('static')), 'sky': bool(o.get('sky')),
            'keys': [str(k) for k, _ in f], 'values': [str(v) for _, v in f], 'components': comps}


def _norm_mat(m):
    return {'name': m['name'], 'texture': m.get('texture') or '', 'alpha': m.get('alpha', 'opaque'),
            'invisible': bool(m.get('invisible')), 'scroll': m.get('scroll') or []}


def _safe(s):
    return re.sub(r'[^A-Za-z0-9 _.\-()]+', '_', str(s)).strip() or 'item'


class Exporter:
    def __init__(self, api, code, mp, folder, pipeline='URP'):
        self.api, self.code, self.mp = api, code, bool(mp)
        self.pipeline = pipeline if pipeline in PIPELINES else 'URP'
        self.lname = f'{code}{"_2P" if mp else ""}'
        self.root = os.path.join(folder, 'Satcom')
        self.lev = os.path.join(self.root, 'Levels', self.lname)
        self.meshes, self.materials, self.mat_index = [], [], {}
        self.textures = {}                                 # texture key -> png file name
        self.alpha, self.scroll = {}, {}
        self.audio = {}                                    # audio name -> wav file name
        self.counts = {}

    # -------------------------------------------------------------- textures / materials
    def _load_textures(self):
        lpath = self.api._level_pck(self.code, self.mp)
        self.ld, self.lts = self.api._archive(lpath)
        self.byname = {}
        for t in self.lts:
            self.byname.setdefault(typemodels.base(t.name).lower(), (self.ld, t))

    def _add_textures_from(self, code, mp):
        d, ts = self.api._archive(self.api._level_pck(code, mp))
        for t in ts:
            self.byname.setdefault(typemodels.base(t.name).lower(), (d, t))

    def _texture(self, key):
        key = (key or '').lower()
        if not key or key not in self.byname:
            return None
        if key not in self.textures:
            d, t = self.byname[key]
            im = texture.to_image(d, t).convert('RGBA')
            fn = _safe(os.path.splitext(key)[0]) + '.png'
            while fn in self.textures.values():
                fn = '_' + fn
            im.save(os.path.join(self.lev, 'Textures', fn))
            self.textures[key] = fn
            a = np.asarray(im.getchannel('A'))
            if a.min() < 200:
                soft = ((a > 24) & (a < 230)).mean()
                self.alpha[key] = 'blend' if soft > 0.15 else 'cut'
        return self.textures[key]

    def _material(self, key, scroll=None):
        key = (key or '').lower()
        mk = (key, tuple(scroll) if scroll else None)
        if mk in self.mat_index:
            return self.mat_index[mk]
        tex = self._texture(key)
        m = {'name': _safe(os.path.splitext(key)[0] if key else 'untextured') + ('_scroll' if scroll else ''),
             'texture': f'Textures/{tex}' if tex else None,
             'alpha': self.alpha.get(key, 'opaque') if tex else 'opaque',
             'invisible': 'invisible' in key}
        if scroll:
            m['scroll'] = [float(x) for x in scroll]
        self.mat_index[mk] = len(self.materials)
        self.materials.append(m)
        return self.mat_index[mk]

    # -------------------------------------------------------------- meshes
    def _write_mesh(self, name, pos, uv, subs, mats, col=None, nrm=None, collider=False):
        fn = f'm{len(self.meshes):04d}.bin'
        with open(os.path.join(self.lev, 'Data~', fn), 'wb') as f:
            f.write(_mesh_bin(pos, uv, subs, col, nrm))
        self.meshes.append({'name': name, 'file': fn, 'materials': mats, 'collider': collider})
        return len(self.meshes) - 1

    def _world(self):
        from . import world
        e = self.api._edit(self.api._level_pck(self.code, self.mp))
        mats = e.materials()
        from . import leveledit
        surf_names = leveledit.SURFACES
        by_key = {}
        for i, (gi, mi) in enumerate(e.ids):
            m = e.track.groups[gi].meshes[mi]
            mesh = e.mesh(i)
            by_key.setdefault((m.mat, bool(mesh.collide)), []).append(i)
        objs = []
        for (mat, collide), ids in sorted(by_key.items()):
            vs, idx, k = [], [], 0
            for i in ids:
                mm = e.mesh(i)
                vs.append(mm.v)
                idx += world.strip_indices(mm.lens, k)
                k += len(mm.v)
            v = np.concatenate(vs)
            pos = v['p'].astype(np.float64)[:, [0, 2, 1]]
            col = np.minimum(v['c'].astype(np.uint16) * 2, 255).astype(np.uint8)
            mi = mats[mat] if mat < len(mats) else {}
            tex = (mi.get('textures') or [''])[0]
            surf = surf_names.get(int(mi.get('surface', 0) or 0), str(mi.get('surface', 0)))
            name = f'{_safe(os.path.splitext(typemodels.base(tex))[0]) if tex else "untextured"} ({surf}{"" if collide else ", drive-through"})'
            mid = self._write_mesh(name, pos, v['uv'], [_turn(idx)], [self._material(typemodels.base(tex) if tex else '')],
                                   col=col, collider=collide)
            objs.append({'name': name, 'parent': 'Surfaces', 'mesh': mid, 'static': True,
                         'fields': [['Surface', surf], ['Material', str(mat)], ['Collides', '1' if collide else '0']]})
        self.counts['surfaces'] = len(objs)
        return objs

    def _model_meshes(self, mdl):
        """Unity meshes for the level's models (one per model, a submesh per part)."""
        out = {}
        for name, pk in mdl['models'].items():
            P, U, N, subs, mats, base = [], [], [], [], [], 0
            for p in pk['parts']:
                pos = np.frombuffer(base64.b64decode(p['pos']), '<f4').reshape(-1, 3)
                nrm = np.frombuffer(base64.b64decode(p['nrm']), '<f4').reshape(-1, 3)
                uv = np.frombuffer(base64.b64decode(p['uv']), '<f4').reshape(-1, 2)
                ix = np.frombuffer(base64.b64decode(p['idx']), '<u4')
                if not len(pos) or not len(ix):
                    continue
                P.append(pos[:, [0, 2, 1]]); N.append(nrm[:, [0, 2, 1]]); U.append(uv)
                subs.append(_turn(ix.astype(np.int64) + base).astype(np.uint32))
                mats.append(self._material(p['tex'], p.get('scroll')))
                base += len(pos)
            if not P:
                continue
            out[name] = self._write_mesh('sky' if name == '__sky__' else os.path.splitext(name)[0],
                                         np.concatenate(P), np.concatenate(U), subs, mats, nrm=np.concatenate(N))
        return out

    # -------------------------------------------------------------- audio
    def _audio_clip(self, name):
        """A sound from AUDIO.MPK ('sfx/x.vag', 'mc3/Group - line.mc3') as a WAV in Audio/."""
        if name in self.audio:
            return self.audio[name]
        fn = None
        try:
            if not hasattr(self, '_audio_idx'):
                self._audio_idx = {it['name'].lower(): it['i'] for it in self.api.audio_list()['items']}
            i = self._audio_idx.get(name.lower())
            if i is not None:
                fn = _safe(name.split('/')[-1].rsplit('.', 1)[0]) + '.wav'
                with open(os.path.join(self.lev, 'Audio', fn), 'wb') as f:
                    f.write(self.api._wav_for(i, 'mod'))
        except Exception:      # noqa: BLE001
            fn = None
        self.audio[name] = f'Audio/{fn}' if fn else None
        return self.audio[name]

    # -------------------------------------------------------------- objects
    def _object(self, b, mdl, mesh_of, voices):
        """One OBJECTS block -> scene entries (the object, plus its trigger boxes)."""
        kind, t = b.kind, b.get('Type')
        name = f'{kind} {b.index}' + (f' {t}' if t and kind not in ('Voice', 'Reverb', 'Waypoint') else '')
        o = {'name': name, 'kind': kind, 'parent': f'Objects/{kind}', 'fields': _fields(b), 'components': []}
        xyz = _xyz(b, 'XYZ')
        hpr = _xyz(b, 'HPR')
        if xyz:
            o['pos'] = _u(xyz)
        if hpr and kind != 'Pfx':
            o['rot'] = unity_rot(hpr_matrix(hpr))
        if kind in ('AI', 'Target', 'Plane', 'Weapon') and t:
            o['models'] = [mesh_of[n] for n in mdl['types'].get(f'{kind}|{t}', []) if n in mesh_of]
        if kind == 'StartPos':
            o['tag'] = 'StartPos'
        lr = (_xyz(b, 'LeftXYZ'), _xyz(b, 'RightXYZ'))
        if kind == 'Waypoint' and all(lr):
            c, r, s = _gate_box(*lr, height=10.0)
            o.update(pos=c, rot=r)
            o['components'].append({'type': 'box', 'size': s, 'trigger': True})
        elif kind == 'Reverb' and all(lr):
            c, r, s = _gate_box(*lr, height=10.0)
            o.update(pos=c, rot=r)
            o['components'].append({'type': 'reverb', 'preset': int(float(t or 0)), 'radius': round(s[0] / 2, 3)})
        elif kind == 'Voice' and all(lr):
            c, r, s = _gate_box(*lr, height=0.0)
            o.update(pos=c, rot=r)
            try:
                line = voices[int(float(t))]
            except (TypeError, ValueError, IndexError):
                line = None
            clip = self._audio_clip(f'mc3/{line}.mc3') if line else None
            if line:
                o['name'] += f' ({line})'
            o['components'].append({'type': 'audio', 'clip': clip, 'volume': 1.0, 'pitch': 1.0, 'spatial': 0.0,
                                    'maxDistance': 500.0})
            o['components'].append({'type': 'sphere', 'radius': round(max(1.0, s[0] / 2), 3), 'trigger': True})
        elif kind == 'Sound':
            nm = b.get('Name') or ''
            clip = self._audio_clip('sfx/' + nm) if nm else None
            f = lambda k, d: float(b.get(k) or d)       # noqa: E731
            o['components'].append({'type': 'audio', 'clip': clip, 'volume': f('Volume', 1), 'pitch': f('Pitch', 1),
                                    'spatial': 1.0, 'maxDistance': f('Distance', 100)})
        elif kind == 'Pfx':
            if hpr:
                o['rot'] = unity_rot(hpr_matrix(hpr))
            o['components'].append({'type': 'particles', 'preset': pfx_preset(t), 'scale': float(b.get('Scale') or 1)})
        out = [o]
        for key in ('TrigXYZ', 'BreakOffTrigXYZ', 'EXYZ'):
            p = _xyz(b, key)
            if p and (key != 'EXYZ'):
                out.append({'name': f'{name} {key}', 'kind': 'Trigger', 'parent': f'Objects/{kind} triggers', 'pos': _u(p),
                            'fields': [['Of', name], ['Field', key]],
                            'components': [{'type': 'box', 'size': [2, 2, 2], 'trigger': True}]})
        return out

    # -------------------------------------------------------------- AI lines
    def _ai_lines(self):
        from . import aifile, track
        files = self.api._p.level_files(self.code, self.mp)
        d = self.api._p.read(files['ai'])
        seg_of = {}
        try:
            for sg in aifile.parse(d)['segments']:
                for k, ln in enumerate(sg['lanes']):
                    if ln.get('name'):
                        seg_of[ln['name']] = f'{sg["name"]} lane {k}'
        except Exception:      # noqa: BLE001
            pass
        lines = []
        for name, pts in track.splines(d):
            if len(pts) < 2:
                continue
            lines.append({'name': seg_of.get(name, name), 'road': name in seg_of,
                          'points': [c for p in pts for c in _u(p)]})
        self.counts['ai_lines'] = len(lines)
        return lines

    # -------------------------------------------------------------- prefabs
    def _prefabs(self, mesh_of, mdl, voices):
        out = []
        for pf in self.api._p.settings.get('prefabs') or []:
            items, missing = [], 0
            for it in pf.get('items') or []:
                if it.get('type') == 'prop':
                    model = it.get('model')
                    if model not in mesh_of and it.get('code'):
                        self._extra_models(it['code'], model, mesh_of)
                    if model not in mesh_of:
                        missing += 1
                        continue
                    p, r, s = trs_from_rows(it['m'])
                    items.append({'name': os.path.splitext(model)[0], 'models': [mesh_of[model]], 'pos': p, 'rot': r, 'scale': s,
                                  'components': [], 'fields': [['Model', model], ['From', str(it.get('code'))]]})
                elif it.get('type') == 'object':
                    blk = objtxt.Block(it.get('kind') or 'AI', 0)
                    blk.fields = [list(f) for f in (it.get('fields') or [])]
                    for e in self._object(blk, mdl, mesh_of, voices):
                        e.pop('parent', None)
                        items.append(e)
            if items:
                out.append({'name': _safe(pf.get('name') or 'Prefab'), 'items': items, 'missing': missing})
        self.counts['prefabs'] = len(out)
        return out

    def _extra_models(self, code, model, mesh_of):
        """A prefab prop from another level: that level's model (and textures)."""
        cache = getattr(self, '_other', {})
        self._other = cache
        if code not in cache:
            try:
                cache[code] = self.api.level_models(code, False)
                self._add_textures_from(code, False)
            except Exception:      # noqa: BLE001
                cache[code] = None
        m = cache[code]
        if m and model in m['models']:
            mesh_of.update(self._model_meshes({'models': {model: m['models'][model]}}))

    # -------------------------------------------------------------- all
    def run(self):
        if os.path.isdir(self.lev):
            shutil.rmtree(self.lev)
        for sub in ('Textures', 'Audio', 'Data~'):
            os.makedirs(os.path.join(self.lev, sub), exist_ok=True)
        unitycs.write(self.root)
        self._load_textures()
        api = self.api
        mdl = api.level_models(self.code, self.mp)
        voices = api._voice_names()
        objects = self._world()
        mesh_of = self._model_meshes(mdl)
        if '__sky__' in mesh_of:
            objects.append({'name': 'Sky', 'parent': 'Sky', 'models': [mesh_of['__sky__']], 'components': [], 'sky': True})
        n_props = 0
        for inst in mdl['instances']:
            if inst['model'] not in mesh_of:
                continue
            p, r, s = trs_from_rows(inst['m'])
            objects.append({'name': os.path.splitext(inst['model'])[0], 'parent': 'Props', 'models': [mesh_of[inst['model']]],
                            'pos': p, 'rot': r, 'scale': s, 'static': True, 'components': [],
                            'fields': [['Model', inst['model']], ['Placed by', inst.get('ext', '')]]})
            n_props += 1
        self.counts['props'] = n_props
        files = api._p.level_files(self.code, self.mp)
        n_obj = 0
        for b in objtxt.parse(api._p.read_text(files['objects'])).blocks:
            objects += self._object(b, mdl, mesh_of, voices)
            n_obj += 1
        self.counts['objects'] = n_obj
        lines = self._ai_lines()
        prefabs = self._prefabs(mesh_of, mdl, voices)
        sun = api._level_sun(self.code, self.mp)
        scene = {'version': 1, 'level': self.lname, 'pipeline': self.pipeline, 'hasSun': bool(sun),
                 'sun': ({'direction': _u(sun['direction']), 'ambient': sun['ambient'], 'diffuse': sun['diffuse']} if sun else
                         {'direction': [0, -1, 0], 'ambient': [0.5, 0.5, 0.5], 'diffuse': [1, 1, 1]}),
                 'materials': [_norm_mat(m) for m in self.materials], 'meshes': self.meshes,
                 'objects': [_norm(o) for o in objects], 'ai_lines': lines,
                 'prefabs': [{'name': p['name'], 'items': [_norm(i) for i in p['items']]} for p in prefabs]}
        with open(os.path.join(self.lev, f'{self.lname}.satcom.json'), 'w', encoding='utf-8') as f:
            json.dump(scene, f, separators=(',', ':'))
        self.counts['textures'] = len(self.textures)
        self.counts['sounds'] = sum(1 for v in self.audio.values() if v)
        return {'saved': self.root, 'level': self.lname, 'counts': self.counts}


def export(api, code, mp, folder, pipeline='URP'):
    return Exporter(api, code, mp, folder, pipeline).run()
