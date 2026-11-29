"""Audio page and Models/Animation page endpoints (mixed into Api)."""
import base64
import io
import http.server
import os
import re
import threading
import urllib.parse

import numpy as np

from . import animations, audio, models, typemodels
from .project import LEVELS


def jkey(name):
    """joint <-> node name match key (the helicopter's joint is '_rotor', its node 'rotor')"""
    return name.lstrip('_').lower()


def _safe_name(s):
    return re.sub(r'[<>:"/\\|?*]+', '_', s).strip() or 'sound'


class _AudioServer:
    """Serves decoded sounds as WAV to the page's <audio> player (long music would
    be too big to pass through the JS bridge). Bound to 127.0.0.1 only."""

    def __init__(self, provider):
        self.provider = provider
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                m = re.fullmatch(r'/sound/(\d+)\.wav', u.path)
                if not m:
                    self.send_error(404)
                    return
                q = urllib.parse.parse_qs(u.query)
                try:
                    data = outer.provider(int(m.group(1)), q.get('src', ['mod'])[0])
                except Exception as e:      # noqa: BLE001
                    self.send_error(500, str(e))
                    return
                start, end = 0, len(data) - 1
                rng = self.headers.get('Range')
                if rng:
                    mm = re.match(r'bytes=(\d*)-(\d*)', rng)
                    if mm:
                        if mm.group(1):
                            start = int(mm.group(1))
                        if mm.group(2):
                            end = min(int(mm.group(2)), end)
                    self.send_response(206)
                    self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
                else:
                    self.send_response(200)
                self.send_header('Content-Type', 'audio/wav')
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Length', str(end - start + 1))
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                try:
                    self.wfile.write(data[start:end + 1])
                except (ConnectionError, OSError):
                    pass

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


class MediaMixin:
    # ================================================================ audio
    def _mpk(self):
        if getattr(self, '_mpk_cache', None) is None:
            d = self._p.read(self._p.AUDIO_PATH, original=True)
            self._mpk_cache = (d, audio.parse(d))
        return self._mpk_cache

    def _sound_bytes(self, i, src='mod'):
        d, ents = self._mpk()
        e = ents[i]
        if src != 'orig':
            mp = self._p.audio_mod_path(e.name)
            if os.path.isfile(mp):
                with open(mp, 'rb') as f:
                    return f.read()
        return d[e.off:e.off + e.size]

    def _wav_for(self, i, src):
        if not hasattr(self, '_wav_cache'):
            self._wav_cache = {}
        b = self._sound_bytes(i, src)
        key = (i, src, len(b), hash(b[:4096]), hash(b[-4096:]))
        if key not in self._wav_cache:
            if len(self._wav_cache) > 6:
                self._wav_cache.clear()
            pcm, rate = audio.decode(b)
            self._wav_cache[key] = audio.to_wav(pcm, rate)
        return self._wav_cache[key]

    def _audio_server(self):
        if getattr(self, '_asrv', None) is None:
            self._asrv = _AudioServer(self._wav_for)
        return self._asrv

    def audio_list(self):
        try:
            d, ents = self._mpk()
        except Exception as e:      # noqa: BLE001
            return {'error': str(e)}
        mods = self._p.audio_mods()
        items = []
        for e in ents:
            sec, grp, label = audio.category(e.name)
            b = self._sound_bytes(e.index)
            inf = audio.info(b)
            if inf['kind'] == 'other':
                continue
            oinf = audio.info(d[e.off:e.off + e.size])
            items.append({'i': e.index, 'name': e.name, 'section': sec, 'group': grp, 'label': label,
                          'kind': inf['kind'], 'rate': inf['rate'], 'channels': inf['channels'],
                          'seconds': round(inf['samples'] / max(inf['rate'], 1), 2),
                          'orig_seconds': round(oinf['samples'] / max(oinf['rate'], 1), 2),
                          'size': len(b), 'orig_size': e.size,
                          'modded': e.name.lstrip('.#') in mods})
        return {'items': items, 'port': self._audio_server().port}

    def audio_export(self, i):
        import webview
        try:
            d, ents = self._mpk()
            e = ents[i]
            fn = _safe_name(e.name.split('/')[-1].rsplit('.', 1)[0]) + '.wav'
            r = self._win.create_file_dialog(webview.SAVE_DIALOG, save_filename=fn, file_types=('WAV audio (*.wav)',))
            if not r:
                return {'cancelled': True}
            out = r if isinstance(r, str) else r[0]
            with open(out, 'wb') as f:
                f.write(self._wav_for(i, 'mod'))
            return {'saved': out}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def audio_export_all(self):
        import webview
        try:
            r = self._win.create_file_dialog(webview.FOLDER_DIALOG)
            if not r:
                return {'cancelled': True}
            root = os.path.join(r if isinstance(r, str) else r[0], 'Spy Hunter audio')
            d, ents = self._mpk()
            n = 0
            for e in ents:
                b = self._sound_bytes(e.index)
                if audio.info(b)['kind'] == 'other':
                    continue
                sec, grp, label = audio.category(e.name)
                folder = os.path.join(root, _safe_name(sec), _safe_name(grp))
                os.makedirs(folder, exist_ok=True)
                pcm, rate = audio.decode(b)
                with open(os.path.join(folder, _safe_name(label) + '.wav'), 'wb') as f:
                    f.write(audio.to_wav(pcm, rate))
                n += 1
            os.startfile(root)
            return {'saved': root, 'count': n}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def audio_import(self, i, path=None):
        """Replace sound i with a WAV (resampled/mixed to the original's format)."""
        import webview
        try:
            if path is None:
                r = self._win.create_file_dialog(webview.OPEN_DIALOG, file_types=('WAV audio (*.wav)',))
                if not r:
                    return {'cancelled': True}
                path = r if isinstance(r, str) else r[0]
            d, ents = self._mpk()
            e = ents[i]
            orig = d[e.off:e.off + e.size]
            with open(path, 'rb') as f:
                pcm, rate = audio.from_wav(f.read())
            nb = audio.encode_like(orig, pcm, rate)
            mp = self._p.audio_mod_path(e.name)
            os.makedirs(os.path.dirname(mp), exist_ok=True)
            with open(mp + '.tmp', 'wb') as f:
                f.write(nb)
            os.replace(mp + '.tmp', mp)
            inf = audio.info(nb)
            return {'ok': True, 'seconds': round(inf['samples'] / inf['rate'], 2),
                    'orig_seconds': round(audio.info(orig)['samples'] / audio.info(orig)['rate'], 2),
                    'size': len(nb), 'orig_size': len(orig), 'rate': inf['rate'], 'channels': inf['channels']}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def audio_revert(self, i):
        try:
            d, ents = self._mpk()
            mp = self._p.audio_mod_path(ents[i].name)
            if os.path.isfile(mp):
                os.remove(mp)
            return {'ok': True}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    # ================================================================ models + animations
    def _model_sources(self):
        out = [{'id': f'{code}/{code}D.PCK', 'tex': f'{code}/{code}.PCK', 'label': f'{name} ({code})'}
               for code, name in LEVELS]
        out.append({'id': 'DATA/MENU.PCK', 'tex': 'DATA/MENU.PCK', 'label': 'Menus (DATA/MENU.PCK)'})
        return out

    def anim_sources(self):
        return {'sources': self._model_sources()}

    def anim_catalog(self, src):
        """Models of one archive, its animations, and which animations fit which model
        (an animation fits when every joint it drives is a named node of the model)."""
        try:
            if not hasattr(self, '_cat'):
                self._cat = {}
            if src not in self._cat:
                d, ts = self._archive(src)
                ms = models.models_in(d)
                mlist = []
                for name, ob in ms.items():
                    if name.lower().endswith('_ext.vk'):
                        continue
                    r = models.read_model(d, ob)
                    if not r or not r['parts']:
                        continue
                    nodes = {n['name'] for n in r['nodes'] if n['name']}
                    mlist.append({'name': name, 'label': typemodels.base(name), 'parts': len(r['parts']),
                                  'verts': int(sum(len(p['v']) for p in r['parts'])), 'nodes': sorted(nodes)})
                alist = []
                for k, a in enumerate(animations.anims_in(d)):
                    alist.append({'i': k, 'name': animations.short(a.path or a.name), 'path': a.path,
                                  'joints': [j['name'] for j in a.joints], 'frames': list(a.extra)})
                for m in mlist:
                    ns = {jkey(x) for x in m['nodes']}
                    m['anims'] = []
                    for a in alist:
                        js = {jkey(x) for x in a['joints']}
                        if js and len(js & ns) >= max(1, 0.8 * len(js)):
                            m['anims'].append(a['i'])
                    del m['nodes']
                # a joint name like 'gun' is shared by unrelated models (the soldiers' clips
                # matched the Nostra hummer): when some candidates share the animation's name,
                # only those keep it
                def stem(x):
                    x = x.lower().rsplit('/', 1)[-1]
                    x = re.sub(r'\.(vk|vkanim)$', '', x)
                    return re.sub(r'(_pieces|_wheels|_blur)+$', '', x)
                for a in alist:
                    cands = [m for m in mlist if a['i'] in m['anims']]
                    ast = re.sub(r'\d+$', '', stem(a['name']))
                    related = [m for m in cands if ast and (stem(m['name']).startswith(ast) or ast.startswith(re.sub(r'\d+$', '', stem(m['name']))))]
                    if related and len(related) < len(cands):
                        for m in cands:
                            if m not in related:
                                m['anims'].remove(a['i'])
                for a in alist:
                    a['models'] = [m['name'] for m in mlist if a['i'] in m['anims']]
                mlist.sort(key=lambda m: (not m['anims'], m['label'].lower()))
                self._cat[src] = {'models': mlist, 'anims': alist}
            return self._cat[src]
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def _rig_pack(self, d, ob, node_base=0, wheel=False):
        r = models.read_model(d, ob)
        parts = []
        for p in r['parts']:
            parts.append({'pos': base64.b64encode(np.ascontiguousarray(p['v']['p'], '<f4').tobytes()).decode(),
                          'nrm': base64.b64encode((p['v']['n'][:, :3].astype('<f4') / 127.0).tobytes()).decode(),
                          'uv': base64.b64encode(np.ascontiguousarray(p['v']['uv'], '<f4').tobytes()).decode(),
                          'idx': base64.b64encode(np.array(models.strip_tris(p['lens']), '<u4').tobytes()).decode(),
                          'tex': typemodels.base(p['tex']).lower() if p['tex'] else '',
                          'node': (p['node'] + node_base) if p['node'] >= 0 else -1,
                          'rest': None if p['node'] >= 0 else np.asarray(p['m']).reshape(-1).tolist(),
                          'wheel': wheel})
        nodes = [{'name': n['name'], 'parent': (n['parent'] + node_base) if n['parent'] >= 0 else -1,
                  'local': np.asarray(n['local']).reshape(-1).tolist()} for n in r['nodes']]
        return parts, nodes

    def anim_model(self, src, model):
        """Model in its own space with its transform hierarchy (+ wheels for vehicles), textured."""
        try:
            d, ts = self._archive(src)
            ms = models.models_in(d)
            parts, nodes = self._rig_pack(d, ms[model])
            stem = model[:-3] if model.lower().endswith('.vk') else model
            wheels = None
            for cand in (stem + '_wheels.vk',):
                if cand in ms and cand != model:
                    wp, wn = self._rig_pack(d, ms[cand], len(nodes), wheel=True)
                    parts += wp
                    nodes += wn
                    wheels = cand
            # the spy car's wheels are separate models the game hangs on its *_carwheel /
            # *_bikewheel nodes (centred wheel geometry, the node's keys place it)
            two = '2' in model
            for suffix, cands in (('carwheel', ('spy2_wheel.vk', 'spy_wheel.vk') if two else ('spy_wheel.vk',)),
                                  ('bikewheel', ('spybike2_wheel.vk', 'spybike_wheel.vk') if two else ('spybike_wheel.vk',))):
                targets = [i for i, n in enumerate(nodes) if n['name'].lower().endswith(suffix)]
                wm = next((c for c in cands if c in ms), None)
                if not targets or not wm:
                    continue
                wr = models.read_model(d, ms[wm])
                for q in wr['parts']:
                    P = (np.c_[q['v']['p'].astype(np.float64), np.ones(len(q['v']))] @ np.asarray(q['m']))[:, :3]
                    pos = base64.b64encode(P.astype('<f4').tobytes()).decode()
                    for ti in targets:
                        parts.append({'pos': pos,
                                      'nrm': base64.b64encode((q['v']['n'][:, :3].astype('<f4') / 127.0).tobytes()).decode(),
                                      'uv': base64.b64encode(np.ascontiguousarray(q['v']['uv'], '<f4').tobytes()).decode(),
                                      'idx': base64.b64encode(np.array(models.strip_tris(q['lens']), '<u4').tobytes()).decode(),
                                      'tex': typemodels.base(q['tex']).lower() if q['tex'] else '',
                                      'node': ti, 'rest': None, 'wheel': True})
                wheels = wheels or wm
            tex_src = next((s['tex'] for s in self._model_sources() if s['id'] == src), src)
            td, tts = self._archive(tex_src)
            imgs, alpha = {}, {}
            wanted = [p['tex'] for p in parts if p['tex']]
            self._tex_images(td, tts, wanted, imgs, alpha)
            if td is not d:
                self._tex_images(d, ts, wanted, imgs, alpha)
            return {'parts': parts, 'nodes': nodes, 'textures': imgs, 'alpha': alpha, 'wheels': wheels}
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def anim_data(self, src, i):
        try:
            d, ts = self._archive(src)
            a = animations.anims_in(d)[int(i)]
            return {'name': animations.short(a.path or a.name), 'frames': list(a.extra),
                    'joints': a.joints}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    # ================================================================ prop placements
    def _dpath(self, code, mp):
        return f'{code}/{"MP" if mp else ""}{code}D.PCK'

    def prop_add(self, code, mp, src_code, model, matrix, box=False):
        """Place a model as a prop (a vkModelRef in the nearest _ext list). A model from
        another level is copied in first, renamed to look native to this level."""
        from . import leveledit, props
        try:
            dpath, lpath = self._dpath(code, mp), self._level_pck(code, mp)
            dd = self._p.read(dpath)
            ld, _ = self._archive(lpath)
            M = [float(x) for row in matrix for x in row] if isinstance(matrix[0], list) else [float(x) for x in matrix]
            nd, nl = dd, ld
            if model not in models.models_in(dd):
                sd = self._p.read(f'{src_code}/{src_code}D.PCK')
                st = self._p.read(f'{src_code}/{src_code}.PCK')
                nd, nl = props.import_model(dd, ld, sd, st, model)
            exts = [e for e in props.ext_models(nd) if e['addable']]
            if not exts:
                return {'error': 'This level has no prop list to add to'}
            p = np.array(M[12:15])
            ext = min(exts, key=lambda e: float(np.sum((np.array(e['centre']) - p) ** 2)) if e['props'] else 1e18)['name']
            nd = props.ensure_before(nd, model, ext)
            nd, moff = props.add_ref(nd, ext, props.ref_name(nd, ext, model), M)
            if box:
                r = models.read_model(nd, models.models_in(nd)[model])
                P = np.concatenate([(np.c_[q['v']['p'], np.ones(len(q['v']))] @ np.asarray(q['m']))[:, :3] for q in r['parts']])
                lo, hi = P.min(0), P.max(0)
                T = np.eye(4); T[3, :3] = (lo + hi) / 2
                Mb = T @ np.asarray(M, np.float64).reshape(4, 4)
                e = leveledit.LevelEdit(nl)
                refs = [self._p.read(f'{c}/{c}.PCK') for c in ('EN2', 'FR1', 'GE1')]
                nl = e.add_shape('block', Mb, np.maximum(hi - lo, 0.2).tolist(), -2, refs)
            self._store_archive(dpath, nd)
            if nl is not ld:
                self._store_archive(lpath, nl)
            self._cat = {}
            return {'ok': True, 'ext': ext, 'moff': moff, 'imported': model not in models.models_in(dd),
                    'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def prop_duplicate(self, code, mp, moff, offset=(4, 0, 0)):
        from . import props
        try:
            dpath = self._dpath(code, mp)
            dd = self._p.read(dpath)
            ext = props.ext_for_offset(dd, int(moff))
            name, flags, m = props.read_ref(dd, int(moff))
            m = list(m)
            for i in range(3):
                m[12 + i] += float(offset[i])
            nd, nm = props.add_ref(dd, ext, name, m, flags)
            self._store_archive(dpath, nd)
            return {'ok': True, 'moff': nm, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def prop_delete(self, code, mp, moff):
        from . import props
        try:
            dpath = self._dpath(code, mp)
            dd = self._p.read(dpath)
            ext = props.ext_for_offset(dd, int(moff))
            if not ext:
                return {'error': 'That prop is not in a prop list'}
            self._store_archive(dpath, props.delete_ref(dd, ext, int(moff)))
            return {'ok': True, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    # ================================================================ full-screen images
    def screens_list(self):
        from . import images
        try:
            items = images.list_screens(self._p.read)
            out = []
            for it in items:
                d = self._p.read(it['path'])
                ob = dict(images.find(d))[it['index']]
                px, _ = images.decode(d, ob)
                out.append(dict(it, thumb=self._img_url(px, 320), modded=self._p.is_modded(it['path'])))
            return {'items': out}
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def _img_url(self, px, width=None):
        from PIL import Image
        im = Image.fromarray(np.asarray(px, np.uint8)[..., :3])
        if width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        bio = io.BytesIO()
        im.save(bio, 'WEBP', quality=88)
        return 'data:image/webp;base64,' + base64.b64encode(bio.getvalue()).decode()

    def screen_image(self, path, index):
        from . import images
        try:
            d = self._p.read(path)
            px, _ = images.decode(d, dict(images.find(d))[int(index)])
            return {'url': self._img_url(px)}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def screen_export(self, path, index):
        import webview
        from . import images
        try:
            d = self._p.read(path)
            ob = dict(images.find(d))[int(index)]
            px, _ = images.decode(d, ob)
            r = self._win.create_file_dialog(webview.SAVE_DIALOG, save_filename=ob.name.replace('.vki', '.png'), file_types=('PNG image (*.png)',))
            if not r:
                return {'cancelled': True}
            out = r if isinstance(r, str) else r[0]
            with open(out, 'wb') as f:
                f.write(images.to_png(px))
            return {'saved': out}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def screen_import(self, path, index, mode='fill', file=None):
        import webview
        from PIL import Image
        from . import images
        try:
            if file is None:
                r = self._win.create_file_dialog(webview.OPEN_DIALOG, file_types=('Images (*.png;*.jpg;*.jpeg;*.bmp;*.webp)',))
                if not r:
                    return {'cancelled': True}
                file = r if isinstance(r, str) else r[0]
            d = self._p.read(path)
            ob = dict(images.find(d))[int(index)]
            rgba = images.fit_image(Image.open(file), 640, 448, mode)
            nd, levels = images.replace(d, ob, rgba)
            self._p.write(path, nd)
            self._arc.pop(path.upper(), None)
            return {'ok': True, 'levels': levels, 'size': len(nd), 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def screen_revert(self, path):
        self._p.revert(path)
        self._arc.pop(path.upper(), None)
        return {'ok': True, 'modded': self._p.modded_files()}

    # ================================================================ game text (in the program)
    ELF = 'SLUS_200.56'

    def text_missions(self):
        from . import gametext
        try:
            return gametext.GameText(self._p.read(self.ELF)).to_json()
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def text_search(self, query):
        from . import gametext
        try:
            if len(query.strip()) < 2:
                return {'items': []}
            items = gametext.search(self._p.read(self.ELF), query.strip())
            return {'items': [{'text': it['text'], 'room': it['room'], 'copies': len(it['offsets'])} for it in items]}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def text_save(self, changes):
        """changes: [[old, new], ...] - every copy of each old text is rewritten."""
        from . import gametext
        try:
            d = self._p.read(self.ELF)
            g = gametext.GameText(d)
            n = 0
            for old, new in changes:
                if old == new:
                    continue
                if old in g.index:
                    g.replace(old, new)
                else:      # text outside the mission block (search results)
                    hit = [it for it in gametext.search(g.d, old, 2000) if it['text'] == old]
                    if not hit:
                        return {'error': 'text not found: ' + old}
                    if len(new.encode('latin1')) > hit[0]['room']:
                        return {'error': f'"{new}" is too long (room for {hit[0]["room"]})'}
                    g.d = gametext.replace_all(g.d, hit[0]['offsets'], old, new)
                    g.index = None or g.index
                n += 1
            self._p.write(self.ELF, g.d)
            return {'ok': True, 'changed': n, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            import traceback
            traceback.print_exc()
            return {'error': str(ex)}

    def text_revert(self):
        self._p.revert(self.ELF)
        return {'ok': True, 'modded': self._p.modded_files()}

    # ================================================================ hit points (in the program)
    def hp_load(self):
        from . import hitpoints
        try:
            cur = hitpoints.read(self._p.read(self.ELF))
            orig = hitpoints.read(self._p.read(self.ELF, original=True))
            for v, o in zip(cur['vehicles'], orig['vehicles']):
                v['orig'] = o['hp']
            for c, o in zip(cur['constants'], orig['constants']):
                c['orig'] = o['value']
            return cur
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def hp_save(self, vehicles, constants):
        """vehicles {index: hp}, constants {addr: value}; written into the program."""
        from . import hitpoints
        try:
            nd = hitpoints.write(self._p.read(self.ELF), vehicles, constants)
            self._p.write(self.ELF, nd)
            return {'ok': True, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def hp_reset(self):
        """Put back the original hit points only (other program edits, like text, stay)."""
        from . import hitpoints
        try:
            orig = hitpoints.read(self._p.read(self.ELF, original=True))
            nd = hitpoints.write(self._p.read(self.ELF), {v['index']: v['hp'] for v in orig['vehicles']},
                                 {c['addr']: c['value'] for c in orig['constants']})
            self._p.write(self.ELF, nd)
            return {'ok': True, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}

    def prop_delete_many(self, code, mp, moffs):
        """Delete several placements (highest offset first, so earlier offsets stay valid)."""
        from . import props
        try:
            dpath = self._dpath(code, mp)
            dd = self._p.read(dpath)
            n = skipped = 0
            for moff in sorted({int(x) for x in moffs}, reverse=True):
                ext = props.ext_for_offset(dd, moff)
                try:
                    dd = props.delete_ref(dd, ext, moff)
                    n += 1
                except ValueError:
                    skipped += 1        # props inside groups: hide those instead
            self._store_archive(dpath, dd)
            return {'ok': True, 'deleted': n, 'skipped': skipped, 'modded': self._p.modded_files()}
        except Exception as ex:     # noqa: BLE001
            return {'error': str(ex)}
