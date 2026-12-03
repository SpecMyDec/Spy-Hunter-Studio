"""Write a model with its animations as glTF binary (.glb) for Blender and other 3D tools.

The model is the same rig the Models & Animations viewer shows (anim_model): a transform
hierarchy whose parts hang on named nodes. Animations become node animations (rotation /
translation / scale channels, LINEAR, times in seconds = key time x frames / 30), so no
skinning is involved. Rules shared with the viewer:

* game matrices are row-vector; read flat they are glTF's column-major layout already
* a joint's quaternion is the conjugate in glTF / three.js terms
* a node's pose = its stored matrix, then the first frame of the first (biggest) fitting
  animation that drives it (parts with placeholder matrices get their real place), then
  the clip's keys
* *_lod and *brake_on parts are left out; the spy car/bike/boat shows the parts of the
  clip's mode (escape clips show all)
* the game is Z-up: a root node turns it to glTF's Y-up so it imports standing
"""
import io
import json
import math
import re
import struct

import numpy as np

ROOT_Q = [-math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)]      # Z-up -> Y-up


def jkey(name):
    return (name or '').lstrip('_').lower()


def _mat_to_trs(flat):
    """Flat 16 (game row-vector order = column-major column-vector matrix) -> T, Q, S."""
    M = np.asarray(flat, np.float64).reshape(4, 4).T      # column-vector form
    t = M[:3, 3].copy()
    A = M[:3, :3].copy()
    s = np.linalg.norm(A, axis=0)
    s[s < 1e-12] = 1e-12
    R = A / s
    if np.linalg.det(R) < 0:
        s[0] = -s[0]
        R[:, 0] = -R[:, 0]
    q = _rot_to_quat(R)
    return t.tolist(), q, s.tolist()


def _rot_to_quat(R):
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0:
        w = math.sqrt(tr + 1.0) * 2
        q = [(R[2, 1] - R[1, 2]) / w, (R[0, 2] - R[2, 0]) / w, (R[1, 0] - R[0, 1]) / w, 0.25 * w]
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        w = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
        q = [0.25 * w, (R[0, 1] + R[1, 0]) / w, (R[0, 2] + R[2, 0]) / w, (R[2, 1] - R[1, 2]) / w]
    elif R[1, 1] > R[2, 2]:
        w = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
        q = [(R[0, 1] + R[1, 0]) / w, 0.25 * w, (R[1, 2] + R[2, 1]) / w, (R[0, 2] - R[2, 0]) / w]
    else:
        w = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
        q = [(R[0, 2] + R[2, 0]) / w, (R[1, 2] + R[2, 1]) / w, 0.25 * w, (R[1, 0] - R[0, 1]) / w]
    n = math.sqrt(sum(x * x for x in q)) or 1.0
    return [x / n for x in q]


def _conj(r):
    return [-r[0], -r[1], -r[2], r[3]]


def _mode_for(anim_name):
    a = (anim_name or '').lower()
    if 'escape' in a:
        return 'all'
    if re.search(r'bike|jetski', a):
        return 'bike'
    return 'car'


class _Buf:
    def __init__(self):
        self.data = bytearray()
        self.views = []
        self.accessors = []

    def view(self, raw, target=None):
        while len(self.data) % 4:
            self.data.append(0)
        v = {'buffer': 0, 'byteOffset': len(self.data), 'byteLength': len(raw)}
        if target:
            v['target'] = target
        self.data += raw
        self.views.append(v)
        return len(self.views) - 1

    def acc(self, arr, kind, ctype=5126, target=None, minmax=False):
        arr = np.ascontiguousarray(arr)
        bv = self.view(arr.tobytes(), target)
        a = {'bufferView': bv, 'componentType': ctype, 'count': int(arr.shape[0]), 'type': kind}
        if minmax:
            a['min'] = arr.min(0).astype(float).tolist() if arr.ndim > 1 else [float(arr.min())]
            a['max'] = arr.max(0).astype(float).tolist() if arr.ndim > 1 else [float(arr.max())]
        self.accessors.append(a)
        return len(self.accessors) - 1


def _normals(P, idx):
    N = np.zeros_like(P)
    tri = idx.reshape(-1, 3)
    a, b, c = P[tri[:, 0]], P[tri[:, 1]], P[tri[:, 2]]
    fn = np.cross(b - a, c - a)
    for k in range(3):
        np.add.at(N, tri[:, k], fn)
    ln = np.linalg.norm(N, axis=1, keepdims=True)
    N = np.where(ln > 1e-12, N / np.maximum(ln, 1e-12), [0.0, 0.0, 1.0])
    return N.astype('<f4')


def build_glb(rig, anims, textures, alpha, name='model', mode_anim=None, base_anims=None):
    """rig: {'parts': [{'pos','uv','idx' (numpy), 'tex', 'node', 'rest', 'wheel'}],
             'nodes': [{'name','parent','local'}]}
    anims: [{'name', 'frames': (a, b), 'joints': [...]}] to export, in order.
    base_anims: the clips that set the base pose (biggest first; default: anims).
    textures: {texname: PNG bytes}; alpha: {texname: 'cut'|'blend'}.
    mode_anim: animation name that picks the spy vehicle's visible mode (default: first)."""
    nodes_in = rig['nodes']
    keys = [jkey(n['name']) for n in nodes_in]
    # node chains for hiding
    chains = []
    for i in range(len(nodes_in)):
        ch, k = [], i
        while k >= 0:
            ch.append(keys[k])
            k = nodes_in[k]['parent']
        chains.append(ch)
    has_modes = 'car_boat' in keys and 'bike_jetski' in keys
    mode = _mode_for(mode_anim if mode_anim is not None else (anims[0]['name'] if anims else ''))

    def hidden(i):
        ch = chains[i]
        if any(re.search(r'_lod$', k) for k in ch) or any(re.search(r'brake_on$', k) for k in ch):
            return True
        if has_modes:
            if mode == 'car' and 'bike_jetski' in ch:
                return True
            if mode == 'bike' and 'car_boat' in ch:
                return True
        return False

    def tracks_for(joints):
        by = {}
        for j in joints:
            by.setdefault(jkey(j['name']), j)
        return {i: by[k] for i, k in enumerate(keys) if k and k in by}

    # rest TRS, then the base pose (first frame of the first fitting clip that drives the node)
    trs = [list(_mat_to_trs(n['local'])) for n in nodes_in]
    covered = set()
    for a in sorted(base_anims if base_anims is not None else anims, key=lambda a: -len(a['joints'])):
        for i, j in tracks_for(a['joints']).items():
            if i in covered:
                continue
            covered.add(i)
            if j['rot']:
                trs[i][1] = _conj(j['rot'][0][1:5])
            if j['pos']:
                trs[i][0] = list(j['pos'][0][1:4])
            if j['scale']:
                trs[i][2] = list(j['scale'][0][1:4])

    buf = _Buf()
    gnodes = [{'name': 'SpyHunter_root', 'rotation': ROOT_Q, 'children': []}]
    node_index = []
    for i, n in enumerate(nodes_in):
        t, q, s = trs[i]
        node_index.append(len(gnodes))
        gnodes.append({'name': n['name'] or f'node{i}', 'translation': [float(x) for x in t],
                       'rotation': [float(x) for x in q], 'scale': [float(x) for x in s], 'children': []})
    for i, n in enumerate(nodes_in):
        par = gnodes[node_index[n['parent']]] if n['parent'] >= 0 else gnodes[0]
        par['children'].append(node_index[i])

    # materials and images
    images, gtex, materials, mat_of = [], [], [], {}

    def material(tex):
        if tex in mat_of:
            return mat_of[tex]
        m = {'name': tex or 'untextured', 'doubleSided': True,
             'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 1.0}}
        if tex and tex in textures:
            bv = buf.view(textures[tex])
            images.append({'bufferView': bv, 'mimeType': 'image/png', 'name': tex})
            gtex.append({'source': len(images) - 1, 'sampler': 0})
            m['pbrMetallicRoughness']['baseColorTexture'] = {'index': len(gtex) - 1}
            if alpha.get(tex) == 'cut':
                m['alphaMode'] = 'MASK'
                m['alphaCutoff'] = 0.35
            elif alpha.get(tex) == 'blend':
                m['alphaMode'] = 'BLEND'
        else:
            m['pbrMetallicRoughness']['baseColorFactor'] = [0.69, 0.72, 0.75, 1.0]
        materials.append(m)
        mat_of[tex] = len(materials) - 1
        return mat_of[tex]

    meshes = []
    for k, p in enumerate(rig['parts']):
        tex = p.get('tex') or ''
        if re.search(r'invisible|shadow', tex):
            continue                                   # drawn fully transparent in the game
        if p['node'] >= 0 and hidden(p['node']):
            continue
        P = np.asarray(p['pos'], '<f4').reshape(-1, 3)
        idx = np.asarray(p['idx'], '<u4').reshape(-1)
        if not len(idx):
            continue
        uv = np.asarray(p['uv'], '<f4').reshape(-1, 2).copy()
        uv[:, 1] = 1.0 - uv[:, 1]
        prim = {'attributes': {'POSITION': buf.acc(P, 'VEC3', target=34962, minmax=True),
                               'NORMAL': buf.acc(_normals(P.astype(np.float64), idx), 'VEC3', target=34962),
                               'TEXCOORD_0': buf.acc(uv, 'VEC2', target=34962)},
                'indices': buf.acc(idx, 'SCALAR', ctype=5125, target=34963),
                'material': material(tex)}
        meshes.append({'name': f'part{k}_{tex or "plain"}', 'primitives': [prim]})
        holder = {'name': f'part{k}', 'mesh': len(meshes) - 1}
        if p['node'] < 0 and p.get('rest'):
            t, q, s = _mat_to_trs(p['rest'])
            holder.update({'translation': t, 'rotation': q, 'scale': s})
        gnodes.append(holder)
        par = gnodes[node_index[p['node']]] if p['node'] >= 0 else gnodes[0]
        par['children'].append(len(gnodes) - 1)

    # animations
    ganims = []
    for a in anims:
        fr = a.get('frames') or (0, 0)
        dur = max(1, fr[1] - fr[0]) / 30.0
        samplers, channels = [], []
        for i, j in tracks_for(a['joints']).items():
            for key, path, w in (('rot', 'rotation', 4), ('pos', 'translation', 3), ('scale', 'scale', 3)):
                ks = j[key]
                if not ks:
                    continue
                T = np.array([k[0] for k in ks], '<f4') * dur
                V = np.array([_conj(k[1:5]) if w == 4 else k[1:4] for k in ks], '<f4')
                # glTF needs strictly increasing times
                keep = np.r_[True, np.diff(T) > 1e-6]
                T, V = T[keep], V[keep]
                if w == 4:                               # shortest-path slerp like three.js
                    for r in range(1, len(V)):
                        if np.dot(V[r], V[r - 1]) < 0:
                            V[r] = -V[r]
                samplers.append({'input': buf.acc(T, 'SCALAR', minmax=True),
                                 'output': buf.acc(V, 'VEC4' if w == 4 else 'VEC3'), 'interpolation': 'LINEAR'})
                channels.append({'sampler': len(samplers) - 1, 'target': {'node': node_index[i], 'path': path}})
        if channels:
            ganims.append({'name': re.sub(r'\.vkanim$', '', a['name'], flags=re.I), 'samplers': samplers,
                           'channels': channels})

    for n in gnodes:
        if not n.get('children'):
            n.pop('children', None)
    gl = {'asset': {'version': '2.0', 'generator': 'Satcom (Spy Hunter modding tool)'},
          'scene': 0, 'scenes': [{'name': name, 'nodes': [0]}], 'nodes': gnodes,
          'meshes': meshes, 'materials': materials, 'accessors': buf.accessors,
          'bufferViews': buf.views, 'buffers': [{'byteLength': 0}]}
    if images:
        gl['images'] = images
        gl['textures'] = gtex
        gl['samplers'] = [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 10497, 'wrapT': 10497}]
    if ganims:
        gl['animations'] = ganims
    while len(buf.data) % 4:
        buf.data.append(0)
    gl['buffers'][0]['byteLength'] = len(buf.data)
    js = json.dumps(gl, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    out = io.BytesIO()
    out.write(struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(buf.data)))
    out.write(struct.pack('<II', len(js), 0x4E4F534A) + js)
    out.write(struct.pack('<II', len(buf.data), 0x004E4942) + bytes(buf.data))
    return out.getvalue(), len(ganims)
