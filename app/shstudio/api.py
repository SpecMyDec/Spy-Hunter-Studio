"""Methods the web UI calls (window.pywebview.api.*). Every method returns
JSON-able data; errors come back as {'error': message}."""
import base64
import functools
import io
import os
import re
import subprocess
import threading
import traceback

import numpy as np

from . import leveledit, models, objtxt, pgcode, tables, texture, track, typemodels, vk, water, world
from .api_media import MediaMixin
from .updater import UpdateMixin
from .project import LEVELS, MISSION, MISSION_NAME, Project

ELF = 'SLUS_200.56'

KIND_ORDER = ['StartPos', 'AI', 'Plane', 'Target', 'Weapon', 'Waypoint', 'SatCom', 'VanDrop',
              'Pfx', 'Sound', 'Reverb', 'Voice', 'Splash']


def safe(fn):
    @functools.wraps(fn)
    def wrap(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except Exception as e:  # report to the UI instead of dying silently
            traceback.print_exc()
            return {'error': str(e) or e.__class__.__name__}
    return wrap


class Api(MediaMixin, UpdateMixin):
    def __init__(self, root):
        self._p = Project(root)
        self._win = None
        self._arc = {}          # archive path -> (bytes, [Texture])
        self._job = {'running': False, 'log': [], 'done': False, 'error': None}
        self._types_cache = None

    def _set_window(self, w):
        self._win = w

    def log(self, msg):
        """JS errors land here (and in the console the Studio was started from)."""
        import sys
        print('[ui]', msg, file=sys.stderr, flush=True)
        return True

    # ------------------------------------------------------------ home
    @safe
    def state(self):
        s = dict(self._p.settings)
        ok, msg = True, ''
        try:
            self._p.iso()
        except Exception as e:
            ok, msg = False, str(e)
        try:
            import platform
            import webview
            engine = f'{platform.system()} - {webview.renderer or "?"}'
        except Exception:      # noqa: BLE001
            engine = ''
        return {'settings': s, 'iso_ok': ok, 'iso_msg': msg,
                'levels': [{'code': c, 'name': n} for c, n in self._levels()],
                'mission15': self._p.mission_on(), 'custom_levels': self._p.custom_codes(),
                'modded': self._p.modded_files(), 'workspace': self._p.root, 'engine': engine}

    @safe
    def set_setting(self, key, value):
        if key not in ('iso', 'pcsx2', 'out_iso'):
            return {'error': 'unknown setting'}
        value = os.path.expanduser((value or '').strip().strip('"').strip("'"))
        if key in ('iso', 'pcsx2') and value and not os.path.exists(value):
            return {'error': f'Not found: {value}'}
        if key == 'out_iso' and value and not os.path.isdir(os.path.dirname(os.path.abspath(value))):
            return {'error': f'That folder does not exist: {os.path.dirname(value)}'}
        self._p.set(key, value)
        self._arc.clear()
        self._types_cache = None
        return self.state()

    @safe
    def theme_set(self, theme):
        """The app's colours (web/theme.js), kept with the workspace settings."""
        if not isinstance(theme, dict):
            return {'error': 'not a theme'}
        self._p.set('theme', theme)
        return True

    @safe
    def theme_save(self, name, theme):
        """Keep a theme under a name (listed with the presets on the Theme page)."""
        name = (name or '').strip()[:40]
        if not name or not isinstance(theme, dict):
            return {'error': 'Give the theme a name'}
        saved = dict(self._p.settings.get('themes_saved') or {})
        saved[name] = dict(theme, name=name)
        self._p.set('themes_saved', saved)
        return {'saved': saved}

    @safe
    def theme_delete(self, name):
        saved = dict(self._p.settings.get('themes_saved') or {})
        saved.pop(name, None)
        self._p.set('themes_saved', saved)
        return {'saved': saved}

    @safe
    def theme_export(self, theme):
        """A theme as a .satheme file (JSON) to keep or give to someone."""
        import json
        import webview
        nm = re.sub(r'[\\/:*?"<>|]+', '_', str(theme.get('name') or 'My theme')).strip() or 'theme'
        r = self._file_dialog(webview.FileDialog.SAVE, save_filename=nm + '.satheme', file_types=('Satcom theme (*.satheme)',))
        if not r:
            return {'cancelled': True}
        path = r[0] if r[0].lower().endswith('.satheme') else r[0] + '.satheme'
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(theme, f, indent=1)
        return {'path': path}

    @safe
    def theme_import(self):
        import json
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Satcom theme (*.satheme)', 'JSON (*.json)'))
        if not r:
            return {'cancelled': True}
        with open(r[0], encoding='utf-8') as f:
            t = json.load(f)
        if not isinstance(t, dict) or not isinstance(t.get('c', {}), dict):
            return {'error': 'That file is not a theme'}
        t.setdefault('name', os.path.splitext(os.path.basename(r[0]))[0])
        return {'theme': t}

    @safe
    def set_debug_mod(self, on):
        """The d-pad debug mod (debugmod.py) in the next built disc, or not."""
        self._p.set('debug_mod', bool(on))
        return self.state()

    @safe
    def browse(self, key):
        import webview
        if key == 'out_iso':
            r = self._file_dialog(webview.FileDialog.SAVE, save_filename='SpyHunter (USA) [Modded].iso',
                                             file_types=('Disc image (*.iso)',))
        else:
            from . import dialogs
            ft = ('Disc image (*.iso)',) if key == 'iso' else dialogs.program_filters()
            r = self._file_dialog(webview.FileDialog.OPEN, file_types=ft)
        if not r:
            return self.state()
        path = r if isinstance(r, str) else r[0]
        return self.set_setting(key, path)

    @safe
    def revert(self, disc_path):
        self._p.revert(disc_path)
        self._arc.pop(disc_path.upper(), None)
        return self.state()

    @safe
    def revert_all(self):
        for f in self._p.modded_files():
            self._p.revert(f)
        self._arc.clear()
        return self.state()

    # ------------------------------------------------------------ mod files (.satmod)
    def _appver(self):
        try:
            return self.version()
        except Exception:      # noqa: BLE001
            return ''

    def _forget_caches(self):
        """After the modded files were swapped wholesale (a mod file loaded)."""
        self._arc.clear()
        self._types_cache = None
        for k in ('_edits', '_cat', '_wav_cache'):
            if hasattr(self, k):
                setattr(self, k, {})

    @safe
    def mod_save(self, name=''):
        """Save the whole mod (every modded file + the mod's settings) as one .satmod file."""
        import webview
        from . import modfile
        if not self._p.modded_files():
            return {'error': 'Nothing is modded yet, so there is no mod to save.'}
        safe_name = re.sub(r'[\\/:*?"<>|]+', '_', (name or 'My Spy Hunter mod').strip()) or 'mod'
        r = self._file_dialog(webview.FileDialog.SAVE, save_filename=safe_name + modfile.EXT,
                              file_types=('Satcom mod (*.satmod)',))
        if not r:
            return {'cancelled': True}
        path = r[0] if r[0].lower().endswith(modfile.EXT) else r[0] + modfile.EXT
        n = modfile.save(self._p, path, name or os.path.splitext(os.path.basename(path))[0], self._appver())
        return {'path': path, 'files': n, 'size': os.path.getsize(path)}

    @safe
    def mod_pick(self):
        """Choose a .satmod to load: its name, date and files, for the confirm question."""
        import webview
        from . import modfile
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Satcom mod (*.satmod)',))
        if not r:
            return {'cancelled': True}
        m = modfile.info(r[0])
        return {'path': r[0], 'name': m.get('name'), 'saved': m.get('saved'), 'app_version': m.get('app_version'),
                'files': m.get('files', [])}

    @safe
    def mod_load(self, path):
        """Replace the current mod with a .satmod (the current one goes to 'Mod backups')."""
        from . import modfile
        if self._job.get('running'):
            return {'error': 'A build is running'}
        meta, bak = modfile.load(self._p, path, self._appver())
        self._forget_caches()
        st = self.state()
        st['loaded'] = {'name': meta.get('name'), 'files': len(meta.get('files', [])), 'backup': bak}
        return st

    @safe
    def mod_backups(self):
        from . import modfile
        d = modfile.backups_dir(self._p)
        out = []
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.endswith(modfile.EXT):
                    f = os.path.join(d, n)
                    out.append({'path': f, 'name': n[:-len(modfile.EXT)], 'time': os.path.getmtime(f), 'size': os.path.getsize(f)})
        return {'backups': sorted(out, key=lambda x: -x['time']), 'dir': d}

    # ------------------------------------------------------------ levels
    def _all_types(self):
        if self._types_cache is None:
            seen = {}
            for code, _ in LEVELS:
                for mp in (False, True):
                    f = self._p.level_files(code, mp)['objects']
                    if not f:
                        continue
                    for b in objtxt.parse(self._p.read_text(f, original=True)).blocks:
                        t = b.get('Type')
                        if t:
                            seen.setdefault(b.kind, set()).add(t)
            # every vehicle type in the program's table can be used anywhere (Save copies
            # in the vehicle when the level does not have it)
            try:
                from . import aitypes
                seen.setdefault('AI', set()).update(t for t in aitypes.bot_types(self._p.read('SLUS_200.56'))
                                                   if t not in aitypes.NOT_ON_DISC)
                # every target type of TARGET.TXT whose model is on the disc (Save copies it in)
                seen.setdefault('Target', set()).update(t for t in self._target_models()
                                                       if t not in aitypes.TARGET_NO_MODEL)
            except Exception:      # noqa: BLE001
                pass
            self._types_cache = {k: sorted(v) for k, v in seen.items()}
        return self._types_cache

    VOX_TABLE, VOX_COUNT = 0x348140, 69      # SpyVoxId -> 'mc3/<group> - <line>.mc3' (PlaySpeech takes id < 0x45)

    def _voice_names(self):
        """The speech lines a Voice gate's Type plays (ShVoiceTrigger -> PlaySpeech(SpyVoxId)),
        read from the program's own table: ['Group - line', ...] by id."""
        if getattr(self, '_vox_cache', None) is None:
            import struct
            out = []
            try:
                d = self._p.read(ELF, original=True)
                for i in range(self.VOX_COUNT):
                    v = struct.unpack_from('<I', d, self.VOX_TABLE - 0xFF000 + 4 * i)[0] - 0xFF000
                    nm = d[v:d.index(b'\0', v)].decode('latin1')
                    out.append(nm.split('/', 1)[-1].rsplit('.', 1)[0])
            except Exception:      # noqa: BLE001
                out = []
            self._vox_cache = out
        return self._vox_cache

    @safe
    def level_load(self, code, mp=False):
        files = self._p.level_files(code, mp)
        if not files['objects']:
            return {'error': f'{code} has no {"multiplayer " if mp else ""}objects file'}
        of = objtxt.parse(self._p.read_text(files['objects']))
        sp = []
        if files['ai']:
            for name, pts in track.splines(self._p.read(files['ai'])):
                sp.append([[round(p[0], 1), round(p[1], 1), round(p[2], 1)] for p in pts])
        npc = tables.parse_npc(self._p.read_text(files['npc'])) if files['npc'] else None
        pfx = tables.parse_pfx(self._p.read_text(files['pfx'])) if files['pfx'] else None
        level_types = {}
        for b in objtxt.parse(self._p.read_text(files['objects'], original=True)).blocks:
            t = b.get('Type')
            if t:
                level_types.setdefault(b.kind, set()).add(t)
        return {'code': code, 'mp': mp, 'files': files,
                'modded': {k: (v and self._p.is_modded(v)) for k, v in files.items()},
                'blocks': [b.to_dict() for b in of.blocks],
                'splines': sp, 'npc': npc, 'pfx': pfx,
                'level_types': {k: sorted(v) for k, v in level_types.items()},
                'all_types': self._all_types(), 'voice_names': self._voice_names(), 'kinds': KIND_ORDER, 'size': self.level_size(code)}

    @safe
    def level_save(self, code, mp, blocks, npc=None, pfx=None):
        files = self._p.level_files(code, mp)
        text = self._p.read_text(files['objects'])
        of = objtxt.parse(text)
        newb = [objtxt.Block.from_dict(o) for o in blocks]
        # every object's lines in the order the game reads them (objtxt.ORDER): it drops an
        # object whose 'Enabled' is not where it expects it (a target's Objective after
        # Enabled, a TrigXYZ before it...)
        for b in newb:
            b.fields = objtxt.game_order(b.kind, b.fields)
        # keep the original indices (the game ships with gaps, e.g. EN2 has no AI 1);
        # only a clash gets the next free number of that kind
        top, seen = {}, set()
        for b in newb:
            top[b.kind] = max(top.get(b.kind, -1), b.index)
        for b in newb:
            if b.index < 0 or (b.kind, b.index) in seen:
                top[b.kind] += 1
                b.index = top[b.kind]
            seen.add((b.kind, b.index))
        of.blocks = newb
        changed = []
        if self._p.write(files['objects'], objtxt.write(of)):
            changed.append(files['objects'])
        if npc is not None and files['npc']:
            if self._p.write(files['npc'], tables.write_npc(self._p.read_text(files['npc']), npc)):
                changed.append(files['npc'])
        if pfx is not None and files['pfx']:
            if self._p.write(files['pfx'], tables.write_pfx(self._p.read_text(files['pfx']), pfx)):
                changed.append(files['pfx'])
        types = {b.get('Type') for b in newb if b.kind == 'AI' and b.get('Type')}
        types |= {r.get('type') for r in (npc or []) if r.get('type')}
        from . import aitypes
        imported = self._ensure_ai_types(code, mp, types - aitypes.blocked(code), self._models_for_blocks(newb))
        npc_added = self._ensure_npc_rows(code, mp, newb)
        res = {'ok': True, 'changed': changed, 'imported': imported, 'npc_added': npc_added,
               'modded': self._p.modded_files()}
        cut = sorted(types & aitypes.NOT_ON_DISC)
        if cut:
            res['warning'] = (f'{", ".join(cut)}: the game has no model for '
                              f'{"this vehicle" if len(cut) == 1 else "these vehicles"} (it was cut before release), '
                              'so it cannot appear in any level. It was left out of the traffic list, so the level still loads; '
                              'pick another type.')
        home = sorted(t for t in types & aitypes.blocked(code) if t in aitypes.HOME_ONLY)
        if home:
            w = (f'{", ".join(home)} only works in its own level ({", ".join(sorted({aitypes.HOME_ONLY[t] for t in home}))}): '
                 'its model crashes the game in any other level. It was left out of the traffic list, so the level still loads.')
            res['warning'] = (res['warning'] + ' ' + w) if res.get('warning') else w
        return res

    def _ensure_npc_rows(self, code, mp, blocks):
        """A placed AI vehicle only appears when the level's traffic list (NPC.TXT) gives
        its type a pool: the game builds that many of each listed type at load and a
        trigger takes a free one (ShTrafficManager::getBot); a type with no pool silently
        never spawns. Types the user placed that the list lacks are added (traffic as
        'civilian', others as 'enemy', pool = how many are placed, at most 3). The
        Proving Grounds have no list at all: one is created and the level's constructor
        patched to read it (pgcode.npc_patch). Types the shipped level already places are
        left as they were. -> [[type, pool]]"""
        from collections import Counter
        from . import aitypes
        special = {'Weapons_Van', 'Weapons_Boat'} | aitypes.blocked(code)   # own trigger / no model / home level only
        placed = Counter(b.get('Type') for b in blocks
                         if b.kind == 'AI' and b.get('Type') and b.get('Type') not in special)
        files = self._p.level_files(code, mp)
        shipped = set()
        try:
            shipped = {b.get('Type') for b in objtxt.parse(self._p.read_text(files['objects'], original=True)).blocks
                       if b.kind == 'AI'}
        except FileNotFoundError:
            pass
        npath = files['npc']
        if not npath and code not in pgcode.LEVEL_CLASS:
            return []
        if not npath:
            npath = f'{code}/{"MP" if mp else ""}NPC.TXT'
        text = self._p.read_text(npath) if npath in [f'{code}/{n}' for n in self._p.list_dir(code)] else ''
        rows = tables.parse_npc(text) if text else []
        # rows this tool added earlier follow what is placed now: fewer placed = a smaller
        # pool, none placed = the row goes (a deleted 18-wheeler's pool of 3 was still built
        # at load, and Panama 2 then ran out of memory and never finished loading)
        # Only rows the tool added itself (remembered in the settings, with the count it
        # set) are adjusted; rows typed on the Traffic tab, or auto rows changed there by
        # hand, are the user's and stay as they are.
        allauto = dict(self._p.settings.get('npc_auto') or {})
        auto = dict(allauto.get(npath) or {})
        trimmed = []
        for r in rows:
            t = r['type']
            if t not in auto or t in shipped:
                trimmed.append(r)
            elif int(r['count']) != int(auto[t]):
                auto.pop(t)                        # changed by hand: the user's now
                trimmed.append(r)
            elif placed.get(t):
                n = min(3, placed[t])
                auto[t] = n
                trimmed.append(dict(r, count=n))
            else:
                auto.pop(t)                        # no longer placed: its pool goes
        changed = [(r['type'], r['count']) for r in trimmed] != [(r['type'], r['count']) for r in rows]
        rows = trimmed
        listed = {r['type'] for r in rows}
        need = sorted(t for t in placed if t not in listed and t not in shipped)

        def remember():
            if auto:
                allauto[npath] = auto
            else:
                allauto.pop(npath, None)
            if allauto != (self._p.settings.get('npc_auto') or {}):
                self._p.set('npc_auto', allauto)
        if not need and not changed:
            remember()
            return []
        added = []
        for t in need:
            n = min(3, placed[t])
            rows.append({'category': 'civilian' if t.startswith('NPC_') else 'enemy', 'type': t, 'count': n})
            added.append([t, n])
            auto[t] = n
        remember()
        if text:
            out = tables.write_npc(text, rows)
        else:
            out = '\r\n'.join(f"{r['category']:<10} {r['type']:<16} {int(r['count'])}" for r in rows) + '\r\n'
        self._p.write(npath, out)
        if code in pgcode.LEVEL_CLASS:
            elf = self._p.read(ELF)
            nd = pgcode.npc_patch(elf, code)
            if nd != elf:
                self._p.write(ELF, nd)
        return added

    def _target_models(self):
        from . import typemodels
        return typemodels.target_models(self._p.read_text('DATA/TARGET.TXT'))

    def _models_for_blocks(self, blocks):
        """(type, model) of the placed targets and SatComs (models the level must have)."""
        tm = self._target_models()
        out = set()
        for b in blocks:
            if b.kind == 'Target' and b.get('Type') in tm:
                out.add((b.get('Type'), tm[b.get('Type')]))
            elif b.kind == 'SatCom':
                out.add(('SatCom', 'sat_comm.vk'))
        return out

    def _ensure_ai_types(self, code, mp, types, models_needed=()):
        """Copy in the vehicles of AI types this level does not ship (from a level that
        does), so the game can build them; likewise the models of models_needed
        ((type, model) of targets and SatComs). -> [(type, source level)]"""
        from . import aitypes
        bt = aitypes.bot_types(self._p.read('SLUS_200.56'))
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        lpath = self._level_pck(code, mp)
        dd = self._p.read(dpath)
        ld, _ = self._archive(lpath)
        nd, nl, done = dd, ld, []
        # types the shipped level already lists are left alone (some shipped traffic lists
        # name vehicles the level does not contain; the game copes, and copying them in
        # only makes the archive bigger - a Germany test with two such extras crashed)
        files = self._p.level_files(code, mp)
        orig = set()
        try:
            for b in objtxt.parse(self._p.read_text(files['objects'], original=True)).blocks:
                if b.kind == 'AI' and b.get('Type'):
                    orig.add(b.get('Type'))
            if files['npc']:
                orig |= {r['type'] for r in tables.parse_npc(self._p.read_text(files['npc'], original=True))}
        except Exception:      # noqa: BLE001
            pass
        shipped_d = self._p.read(dpath, original=True)
        # an enemy that drops barrels / mines / bombs needs those models too
        extra = [m for m in aitypes.weapon_models(self._p.read('SLUS_200.56')) if 'laser' not in m.lower()]
        for t in sorted(set(types) - orig):
            rec = bt.get(t)
            if not rec or aitypes.has_type(shipped_d, rec['model']):
                continue        # the level ships this vehicle
            # copied in (now or by an earlier save): import_type adds only what is missing,
            # e.g. a dependency an older version did not copy
            # story archives first, then the 2-player ones (the flatbed truck is only in MPGE1D)
            sources = [(f'{c}/{c}D.PCK', f'{c}/{c}.PCK', c) for c, _n in LEVELS] + \
                      [(f'{c}/MP{c}D.PCK', f'{c}/MP{c}.PCK', c + ' 2-player') for c, _n in LEVELS]
            for sdp, stp, src in sources:
                try:
                    sd = self._p.read(sdp, original=True)
                except FileNotFoundError:
                    continue
                if aitypes.has_type(sd, rec['model']):
                    st = self._p.read(stp, original=True)
                    try:
                        nd, nl, cop = aitypes.import_type(nd, nl, sd, st, rec['model'],
                                                          () if t.startswith('NPC_') else extra)
                    except aitypes.MissingSequence:
                        continue        # e.g. KW2's Sedan (its water mine): try the next level
                    if cop:
                        done.append([t, src])
                    break
        # targets and SatComs of types the level does not ship (IES_chopper_gate in Panama
        # 2, a SatCom in a second-half level: sat_comm.vk is only in the first-half levels'
        # archives): their model (+ animation, textures, debris models) is copied in too, or
        # the target is never built / the level crashes
        from . import chopperfix
        for t, model in sorted(set(models_needed or ())):
            if not model or aitypes.has_type(shipped_d, model):
                continue
            for c, _n in LEVELS:
                found = False
                for pre in ('', 'MP'):
                    try:
                        sd = self._p.read(f'{c}/{pre}{c}D.PCK', original=True)
                    except FileNotFoundError:
                        continue
                    if not aitypes.has_type(sd, model):
                        continue
                    try:
                        # the gate chopper's rotor animation comes too (chopperfix.py loads it)
                        ex = [chopperfix.HELI_ANIM_NAME] if model.lower() == 'ies_chopper_gate.vk' else []
                        nd, nl, cop = aitypes.import_type(nd, nl, sd, self._p.read(f'{c}/{pre}{c}.PCK', original=True), model, ex)
                    except (aitypes.MissingSequence, KeyError):
                        continue
                    if cop:
                        done.append([t, c + (' 2-player' if pre else '')])
                    found = True
                    break
                if found:
                    break
        # repair: copied models ahead of a model they name (an 18-wheeler copied into PAN2 by
        # 1.11 or older sat in front of PAN2's own boat_piece.vk: no load)
        # repair: a copied model naming a model the level lacks (a library prop added by 1.11
        # or older came without its <name>_pieces.vk debris: the level stopped loading halfway)
        from . import props as _props, vkstream
        shipped_paths = {(p.cls, p.path) for p in vkstream.split(shipped_d)[0]}
        for _round in range(4):
            pcs_now = vkstream.split(nd)[0]
            have_now = {(p.path or '').replace(chr(92), '/').split('/')[-1].lower() for p in pcs_now}
            lacking = set()
            for p in pcs_now:
                if p.cls != 'vkModel' or (p.cls, p.path) in shipped_paths:
                    continue
                for m in re.finditer(rb'([A-Za-z0-9_./\\-]+\.vk)\x00', p.body):
                    n = m.group(1).decode('latin1').replace(chr(92), '/').split('/')[-1]
                    if n.lower() not in have_now:
                        lacking.add(n)
            if not lacking:
                break
            for n in sorted(lacking):
                for c, _n in LEVELS:
                    try:
                        sd = self._p.read(f'{c}/{c}D.PCK', original=True)
                    except FileNotFoundError:
                        continue
                    sm = {k.lower(): k for k in models.models_in(sd)}
                    if n.lower() in sm:
                        nd, nl = _props.import_model(nd, nl, sd, self._p.read(f'{c}/{c}.PCK', original=True), sm[n.lower()])
                        done.append([n, c])
                        break
        nd, moved = aitypes.fix_order(nd, shipped_d)
        for mname in moved:
            done.append([mname, 'reordered'])
        # repair: a sequence the level's models name but it lacks (a Sedan copied from KW2
        # by 1.8.2 or older brought its water mine without mine_bolt.vkts: no load)
        lost = [n for n in aitypes.missing_sequences(nd)
                if n not in aitypes.missing_sequences(shipped_d)]
        for c, _n in LEVELS:
            if not lost:
                break
            try:
                sd = self._p.read(f'{c}/{c}D.PCK', original=True)
                st = self._p.read(f'{c}/{c}.PCK', original=True)
            except FileNotFoundError:
                continue
            nd, nl, got = aitypes.add_sequences(nd, nl, sd, st, lost)
            for g in got:
                done.append([g, c])
            lost = [n for n in lost if n not in got]
        if nd is not dd:
            self._store_archive(dpath, nd)
        if nl is not ld:
            self._store_archive(lpath, nl)
        return done

    @safe
    def level_revert(self, code, mp):
        """Back to the shipped level: every modded file in the level's folder, story and
        2-player (they share the AI track and water, and a resize changes both): objects,
        traffic, effects, geometry archives, model/prop archives. For the Proving Grounds
        the position numbers a resize scaled in the game program are put back too."""
        reverted = []
        for name in self._p.list_dir(code):
            path = f'{code}/{name}'
            if self._p.is_modded(path):
                self._p.revert(path)
                reverted.append(path)
            self._arc.pop(path.upper(), None)
            if hasattr(self, '_edits'):
                self._edits.pop(path.upper(), None)
        if self._p.is_modded(ELF):              # this level's player car back to the game's choice
            from . import playercar
            cur, orig = self._p.read(ELF), self._p.read(ELF, original=True)
            nd = playercar.set_level(cur, orig, self._level_no(code), 0)
            if nd != cur:
                if nd == orig:
                    self._p.revert(ELF)
                else:
                    self._p.write(ELF, nd)
                reverted.append(ELF)
        if self._p.is_custom(code):
            self._p.write(f'{code}/OBJECTS.TXT', self._blank_mission())
            self._sync_mission_sky()
        _ld = dict(self._p.settings.get('leveldraw') or {})
        if code in _ld and not self._p.is_custom(code):                          # draw distance and sky turn too
            del _ld[code]
            self._p.set('leveldraw', _ld)
            reverted.append('draw distance')
        _ob = dict(self._p.settings.get('objectives') or {})
        if code in _ob and not self._p.is_custom(code):                          # the level's own objectives list goes too
            del _ob[code]
            self._p.set('objectives', _ob)
            reverted.append('objectives')
        if self._p.is_modded(ELF) and not self._p.is_custom(code):   # music, sky and weapons back to the game's
            from . import levelmods
            cur, orig = self._p.read(ELF), self._p.read(ELF, original=True)
            nd = levelmods.restore_level(cur, orig, code)
            if nd != cur:
                if nd == orig:
                    self._p.revert(ELF)
                else:
                    self._p.write(ELF, nd)
                reverted.append(ELF)
        if code in pgcode.LEVEL_CLASS and self._p.is_modded(ELF):
            cur, orig = self._p.read(ELF), self._p.read(ELF, original=True)
            nd = pgcode.npc_restore(pgcode.restore(cur, orig, pgcode.LEVEL_CLASS[code]), orig, code)
            nd = pgcode.nohit_restore(nd, orig, code)
            if nd != cur:
                if nd == orig:
                    self._p.revert(ELF)
                else:
                    self._p.write(ELF, nd)
                reverted.append(ELF)
        self._cat = {}
        self._lib = None
        r = self.level_load(code, mp)
        r['reverted'] = reverted
        return r

    # ------------------------------------------------------------ level settings
    def _put_file(self, path, data):
        """Write a disc file (back to the original when it matches), drop cached copies."""
        if data == self._p.read(path, original=True):
            if self._p.is_modded(path):
                self._p.revert(path)
        else:
            self._p.write(path, data)
        self._arc.pop(path.upper(), None)
        if hasattr(self, '_edits'):
            self._edits.pop(path.upper(), None)

    def _put_elf(self, nd):
        cur = self._p.read(ELF)
        if nd == cur:
            return False
        if nd == self._p.read(ELF, original=True):
            self._p.revert(ELF)
        else:
            self._p.write(ELF, nd)
        return True

    def _level_arcs(self, code):
        """[(XX.PCK path, XXD.PCK path)] story and 2-player, those on the disc."""
        names = {n.upper() for n in self._p.list_dir(code)}
        out = []
        for mp in ('', 'MP'):
            a, d = f'{mp}{code}.PCK', f'{mp}{code}D.PCK'
            if a.upper() in names and d.upper() in names:
                out.append((f'{code}/{a}', f'{code}/{d}'))
        return out

    @safe
    def level_settings(self, code):
        """Music, sky, sun light and weapons of a level (levelmods.py)."""
        from . import levelmods as M
        elf = self._p.read(ELF)
        orig = self._p.read(ELF, original=True)
        if self._p.is_custom(code):
            dp = self._level_arcs(code)[0][1]
            return {'mission': True, 'shared_with': 'KW1', 'customs': self._p.custom_codes(),
                    'sun': M.sun_get(self._p.read(dp)), 'sun_default': M.sun_get(self._p.read(dp, original=True)),
                    'texts': self.custom_level_get(code), 'draw': self._draw_of(code), **self._start_of(code)}
        mi, mo = M.music_get(elf, code), M.music_get(orig, code)
        sky, sky0 = M.sky_get(elf, code), M.sky_get(orig, code)
        dp = self._level_arcs(code)[0][1]
        sun, sun0 = M.sun_get(self._p.read(dp)), M.sun_get(self._p.read(dp, original=True))
        slots, ammo, own = M.weapons_get(elf, code)
        return {
            'music': mi, 'music_default': mo, 'music_list': [n for n, _v in M.MUSIC],
            'sky': sky, 'sky_default': sky0, 'skies': [[k, v[1]] for k, v in M.SKIES.items()],
            'sun': sun, 'sun_default': sun0,
            'weapons': slots, 'ammo': ammo, 'weapons_own': own,
            'weapons_default': dict(zip([k for k, *_r in M.SLOTS], M.VANILLA[code])),
            'slots': [[k, label, opts] for k, _off, label, opts in M.SLOTS],
            'ammo_default': {k: M.vanilla_ammo(code, k, slots.get(k)) for k in M.AMMO},
            'draw': self._draw_of(code), **self._start_of(code),
        }

    def _start_of(self, code):
        """Time limit and the weapons selected at the start (levelstart.py)."""
        from . import levelmods as M, levelstart as LS
        key = self._slot(code)
        times = self._p.settings.get('level_times') or {}
        start = (self._p.settings.get('start_weapons') or {}).get(key) or [0, 0]
        t0 = LS.defaults(self._p.mission_on())[LS.LEVEL_CODES.index(key)]
        slots = M.weapons_get(self._p.read(ELF), 'KW1' if key == MISSION else code)[0]
        have_o = [i for i, k in enumerate(('gun', 'missile', 'emp', 'rail')) if slots.get(k, -1) != -1]
        have_d = [i for i, k in enumerate(('oil', 'smoke', 'flame')) if slots.get(k, -1) != -1]
        return {'time': times.get(key, t0), 'time_default': t0, 'start': start,
                'start_offensive': [[i, LS.OFFENSIVE[i]] for i in have_o], 'start_defensive': [[i, LS.DEFENSIVE[i]] for i in have_d],
                'time_range': [LS.TIME_MIN, LS.TIME_MAX]}

    @safe
    def level_start_set(self, code, time=None, start=None):
        """time: seconds (None = the game's); start: [offensive 0-3, defensive 0-2] (None = gun + oil)."""
        from . import levelstart as LS
        key = self._slot(code)
        times = dict(self._p.settings.get('level_times') or {})
        sw = dict(self._p.settings.get('start_weapons') or {})
        t0 = LS.defaults(self._p.mission_on())[LS.LEVEL_CODES.index(key)]
        if time is None or int(round(float(time))) == t0:
            times.pop(key, None)
        else:
            times[key] = time
        if start is None or not any(start):
            sw.pop(key, None)
        else:
            sw[key] = start
        times, sw = LS.normalize(times, sw)
        self._p.set('level_times', times)
        self._p.set('start_weapons', sw)
        return {'ok': True, **self._start_of(code)}

    def _slot(self, code):
        """Settings key of a level: every custom level shares level 0's ('TEST')."""
        return MISSION if self._p.is_custom(code) else code

    def _draw_of(self, code):
        v = (self._p.settings.get('leveldraw') or {}).get(self._slot(code)) or {}
        return {'dist': float(v.get('dist') or 1), 'sky_rot': int(v.get('sky_rot') or 0)}

    @safe
    def level_draw_set(self, code, dist=None, sky_rot=None):
        """Draw distance (1-5x) and sky dome turn (0-359 degrees) of a level (leveldraw.py,
        patched into the built disc)."""
        from . import leveldraw
        code = self._slot(code)
        allv = dict(self._p.settings.get('leveldraw') or {})
        cur = dict(allv.get(code) or {})
        if dist is not None:
            cur['dist'] = dist
        if sky_rot is not None:
            cur['sky_rot'] = sky_rot
        allv[code] = cur
        self._p.set('leveldraw', leveldraw.normalize(allv))
        return {'ok': True, 'draw': self._draw_of(code)}

    # ------------------------------------------------------------ upgrade screen (upgrade.py)
    def _upgrade_pck(self, code):
        return self._level_pck(code, False)

    @safe
    def upgrade_get(self, code):
        from . import upgrade as U
        key = self._slot(code)
        if key not in U.LEVELS:
            return {'available': False}
        texts = self._p.settings.get('upgrade_texts') or {}
        path = self._upgrade_pck(code)
        d = self._p.read(path)
        t = U.find_texture(d, U.PIC_NAME)
        custom = t is not None
        if t is None:
            t = U.find_texture(d, U.LEVELS[key][4])
        png = self._png(texture.to_image(d, t)) if t is not None else None
        return {'available': True, 'text': texts.get(key, ''), 'text_default': U.LEVELS[key][1], 'picture': png,
                'custom_picture': custom, 'max': U.MAX_LEN if key != MISSION else U.NONE_ROOM - 1,
                'shared': key == MISSION}

    @safe
    def upgrade_set(self, code, text):
        from . import upgrade as U
        key = self._slot(code)
        texts = dict(self._p.settings.get('upgrade_texts') or {})
        t = U.clean(text)
        if not t or t == U.LEVELS[key][1]:
            texts.pop(key, None)
        else:
            texts[key] = t
        orig = self._p.read(ELF, original=True)
        U.patch(orig, orig, texts, ())             # checks the pool room now
        self._p.set('upgrade_texts', texts)
        return self.upgrade_get(code)

    @safe
    def upgrade_pic(self, code):
        import webview
        from PIL import Image
        from . import upgrade as U
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Images (*.png;*.jpg;*.jpeg;*.bmp;*.tga)',))
        if not r:
            return {'cancelled': True}
        f = r if isinstance(r, str) else r[0]
        path = self._upgrade_pck(code)
        with Image.open(f) as im:
            nd = U.set_picture(self._p.read(path), im)
        self._store_archive(path, nd)
        self._arc.pop(path.upper(), None)
        return self.upgrade_get(code)

    @safe
    def upgrade_pic_reset(self, code):
        from . import upgrade as U, vkstream
        path = self._upgrade_pck(code)
        pcs, tail = vkstream.split(self._p.read(path))
        keep = [p for p in pcs if not (p.cls == 'vkDMATexture' and p.name == U.PIC_NAME)]
        if len(keep) != len(pcs):
            self._store_archive(path, vkstream.join(keep, tail))
            self._arc.pop(path.upper(), None)
        return self.upgrade_get(code)

    # ------------------------------------------------------------ memory budget (membudget.py)
    def _purge_plan(self, code, mp):
        """What Purge would take out of the level (story or 2-player): models, animations
        and texture sequences Satcom copied in (not in the shipped archive) that nothing
        needs any more, and textures Satcom added that nothing names any more.
        Needed: the vehicles of the AI / traffic types used (aitypes.type_pieces), the
        models of the targets and SatComs placed, the player car copies (player.vk,
        player2.vk ... the disguise loader reads), and everything the kept objects name (prop lists name
        their models, models their debris, sequences their frames), repeated until nothing
        new is kept. Shipped objects are never removed (the program may look them up).
        -> (new D bytes, new XX bytes, report)"""
        from . import aitypes, objlevel, vkstream
        files = self._p.level_files(code, mp)
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        lpath = self._level_pck(code, mp)
        dd, ld = self._p.read(dpath), self._p.read(lpath)
        shipped_d, shipped_l = self._p.read(dpath, original=True), self._p.read(lpath, original=True)

        def base(x):
            return (x or '').replace(chr(92), '/').split('/')[-1].lower()

        def fname(q):           # its file name (an animation's object name is a joint's, e.g. 'rotor')
            b = base(q.path)
            return b if b else (base(q.name) if '.' in base(q.name) else '')
        dp, dtail = vkstream.split(dd)
        ship_keys = {(q.cls, base(q.path)) for q in vkstream.split(shipped_d)[0]}
        kinds = ('vkModel', 'vkJointAnimation', 'vkTextureSequence')
        cand = {i for i, q in enumerate(dp) if q.cls in kinds and (q.cls, base(q.path)) not in ship_keys}
        keep = set(range(len(dp))) - cand
        # (not every name the program holds: its vehicle table names every vehicle model and
        # each level's code names its own, which would keep a deleted enemy half-way)
        from . import playercar
        pnames = {n.lower() for pair in playercar.VEH_NAMES for n in pair}
        keep |= {i for i in cand if base(dp[i].path) in pnames
                 or any(base(dp[i].path).startswith(n[:-3] + '_') or base(dp[i].path).startswith(n[:-3] + '.')
                        for n in pnames if n.endswith('.vk') and '_' not in n)}
        elf_names = objlevel.names_in(self._p.read(ELF))
        bt = aitypes.bot_types(self._p.read(ELF))
        # names the program holds stay (the 2-player spy car's mp_interceptor.vk, spy_wheel.vk ...),
        # except the vehicles, targets and SatComs: those stay only while the level uses them
        stems = {aitypes._stem(r['model']).lower() for r in bt.values()}
        stems |= {aitypes._stem(m).lower() for m in self._target_models().values()} | {'sat_comm'}

        def governed(b):
            return any(b.startswith(st) and b[len(st):len(st) + 1] in ('.', '_') or
                       (b.startswith(st) and b[len(st):len(st) + 1].isdigit() and b.endswith('.vkanim')) for st in stems)
        keep |= {i for i in cand if fname(dp[i]) in elf_names and not governed(fname(dp[i]))}
        blocks = objtxt.parse(self._p.read_text(files['objects'])).blocks if files['objects'] else []
        types = {b.get('Type') for b in blocks if b.kind == 'AI' and b.get('Type')}
        if files['npc']:
            types |= {r['type'] for r in tables.parse_npc(self._p.read_text(files['npc']))}
        extra = [m for m in aitypes.weapon_models(self._p.read(ELF)) if 'laser' not in m.lower()]
        for t in types:
            if t in bt:
                keep |= set(aitypes.type_pieces(dd, bt[t]['model'], () if t.startswith('NPC_') else extra))
        for _t, model in self._models_for_blocks(blocks):
            keep |= set(aitypes.type_pieces(dd, model))
        # the spy car this level uses (Player car) and the vehicles of its stages
        try:
            pc = self.player_car_get(code)
            files_car = playercar.CAR_MODELS.get(pc.get('effective'))
            if files_car:
                want = {files_car[0].lower(), files_car[2].lower()} | {f.lower() for f in files_car[1]}
                keep |= {i for i in cand if fname(dp[i]) in want}
            for v in pc.get('stages') or []:
                if v in bt:
                    keep |= set(aitypes.type_pieces(dd, bt[v]['model']))
        except Exception:      # noqa: BLE001  (a custom level without a level number)
            pass
        while True:                     # whatever a kept object names stays too
            named = set()
            for i in keep:
                named |= objlevel.names_in(dp[i].body)
            more = {i for i in cand - keep if fname(dp[i]) and fname(dp[i]) in named}
            if not more:
                break
            keep |= more
        drop = sorted(cand - keep)
        rep = {'models': [fname(dp[i]) or dp[i].cls for i in drop],
               'model_kb': sum(len(dp[i].body) for i in drop) // 1024}
        new_d = vkstream.join([q for i, q in enumerate(dp) if i not in set(drop)], dtail) if drop else dd
        # textures Satcom added (not in the shipped archive) that no object of the level's two
        # archives (after the purge) nor the program names
        lp, ltail = vkstream.split(ld)
        ship_tex = {base(q.name) for q in vkstream.split(shipped_l)[0] if q.cls == 'vkDMATexture'}
        named = set(elf_names)
        for q in vkstream.split(new_d)[0]:
            named |= objlevel.names_in(q.body)
        for q in lp:
            if q.cls != 'vkDMATexture':
                named |= objlevel.names_in(q.body)
        named |= {'upgrade.rgba', objlevel.INVISIBLE}
        tdrop = [i for i, q in enumerate(lp) if q.cls == 'vkDMATexture' and base(q.name) not in ship_tex
                 and base(q.name) not in named]
        rep['textures'] = [base(lp[i].name) for i in tdrop]
        rep['texture_kb'] = sum(len(lp[i].body) for i in tdrop) // 1024
        new_l = vkstream.join([q for i, q in enumerate(lp) if i not in set(tdrop)], ltail) if tdrop else ld
        return new_d, new_l, rep

    @safe
    def level_purge(self, code, mp=False, apply=False):
        """Take out what the level no longer uses (_purge_plan): apply=False only reports."""
        new_d, new_l, rep = self._purge_plan(code, mp)
        if apply and (rep['models'] or rep['textures']):
            if rep['models']:
                self._store_archive(f'{code}/{"MP" if mp else ""}{code}D.PCK', new_d)
            if rep['textures']:
                self._store_archive(self._level_pck(code, mp), new_l)
            self._cat = {}
            rep['done'] = True
            rep['modded'] = self._p.modded_files()
        return rep

    @safe
    def level_memory(self, code, mp=False):
        """Estimated game memory of the level as it is saved now (static + dynamic arenas)."""
        from . import membudget
        files = self._p.level_files(code, mp)
        lpath = self._level_pck(code, mp)
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        wtr = self.level_water(code).get('path')
        npc = tables.parse_npc(self._p.read_text(files['npc'])) if files.get('npc') else []
        r = membudget.estimate(self._p.read(lpath), self._p.read(dpath), self._p.read(wtr) if wtr else None, npc,
                               bool(self._p.settings.get('ram128')))
        r['code'] = code
        return r

    @safe
    def aspect_set(self, aspect):
        from . import widescreen
        aspect = aspect if aspect in widescreen.ASPECTS else ''
        self._p.set('aspect', aspect)
        return {'ok': True, 'aspect': aspect}

    @safe
    def ram128_set(self, on):
        self._p.set('ram128', bool(on))
        return {'ok': True, 'ram128': bool(on)}

    # ------------------------------------------------------------ HUD layout (hud.py)
    def _hud_pictures(self):
        """{texture name: PNG data URL} of the HUD sprites, from Proving Grounds 1's archive
        (as modded). The console sprites' textures sit inside their sprite objects, which
        the Textures page does not list, so they are found by name here."""
        import bisect
        import struct
        from . import hud
        names = {n for _p, _k, n, _x, _y, _f in hud.PREVIEW}
        d = self._p.read('PG1/PG1.PCK')
        key = (len(d), hash(d))
        if getattr(self, '_hud_pics', (None,))[0] == key:
            return self._hud_pics[1]
        out = {}
        for t in texture.textures(d)[0]:
            n = t.name.replace('\\', '/').split('/')[-1]
            if n in names and n not in out:
                out[n] = self._png(texture.to_image(d, t))
        mag = [m.start() for m in re.finditer(re.escape(vk.MAGIC), d)]
        for m in re.finditer(rb'vkDMATexture\x00[\x00-\xff]\x00\x00\x03\x00\x00\x00\x00', d):
            p = m.end()
            ln = struct.unpack_from('<I', d, p)[0]
            n = d[p + 4:p + 3 + ln].decode('latin1', 'replace')
            if n not in names or n in out:
                continue
            ob = vk.Obj()
            ob.name, ob.cls, ob.data_off, ob.start = n, 'vkDMATexture', p + 4 + ln, m.start()
            k = bisect.bisect_right(mag, m.start())
            ob.end = mag[k] if k < len(mag) else len(d)
            try:
                out[n] = self._png(texture.to_image(d, texture.parse(d, ob)))
            except (ValueError, struct.error):
                pass
        self._hud_pics = (key, out)
        return out

    @safe
    def hud_get(self):
        from . import hud
        return {'layout': hud.normalize(self._p.settings.get('hud') or {}),
                'edges': hud.normalize_edges(self._p.settings.get('hud_edges') or {}),
                'pieces': [{'key': p['key'], 'label': p['label'], 'pod': p['pod']} for p in hud.PIECES],
                'preview': [list(x) for x in hud.PREVIEW], 'text': [list(x) for x in hud.PREVIEW_TEXT],
                'anchor': hud.ANCHOR, 'bar': hud.BAR, 'screen': hud.SCREEN, 'limit': hud.LIMIT,
                'pod_pivot': hud.POD_PIVOT, 'bar_pivot': hud.BAR_PIVOT, 'scale_range': [hud.SCALE_MIN, hud.SCALE_MAX],
                'centres': {p['key']: hud.piece_centre(p['key']) for p in hud.PIECES if p['pod']},
                'pictures': self._hud_pictures()}

    @safe
    def hud_set(self, layout=None, edges=None):
        """The HUD layout ({piece: [dx, dy]}; None = the game's) and the pieces' anchors on
        wider screens ({piece: 'left' / 'centre' / 'right'}, left out = Auto), patched into
        the built disc."""
        from . import hud, widescreen
        lay = hud.normalize(layout or {})
        ed = hud.normalize_edges(edges or {})
        orig = self._p.read(ELF, original=True)
        hud.patch(orig, orig, lay)          # checks the sites and the offsets now, not at build time
        hud.patch(orig, orig, lay, widescreen.squeeze('32:9'), ed)   # and the widest screen's offsets
        self._p.set('hud', lay)
        self._p.set('hud_edges', ed)
        return {'ok': True, 'layout': lay, 'edges': ed}

    # ------------------------------------------------------------ ISO backups (the last 5 builds)
    @safe
    def iso_backups(self):
        return {'backups': [{'path': f, 'name': os.path.basename(f), 'time': t, 'size': s} for f, t, s in self._p.backups()],
                'kept': self._p.BACKUPS_KEPT, 'out': self._p.settings.get('out_iso'),
                'out_exists': bool(self._p.settings.get('out_iso')) and os.path.isfile(self._p.settings['out_iso'])}

    @safe
    def iso_backup_restore(self, path):
        """An earlier build becomes the modded ISO again (Play modded starts it); the current
        one goes into the backups in its place."""
        if self._job.get('running'):
            return {'error': 'A build is running'}
        path = os.path.abspath(path)
        if path not in {os.path.abspath(f) for f, _t, _s in self._p.backups()}:
            return {'error': 'Not one of the kept ISOs'}
        out = self._p.settings['out_iso']
        tmp = path + '.restore'
        os.replace(path, tmp)
        try:
            self._p.backup_output()
        finally:
            os.replace(tmp, out)
        return self.iso_backups()

    # ------------------------------------------------------------ prefabs (groups of objects and props)
    @safe
    def prefab_list(self):
        return {'prefabs': list(self._p.settings.get('prefabs') or [])}

    @safe
    def prefab_save(self, name, items):
        """A prefab: objects (kind + fields, points relative to the group's centre) and props
        (source level, model, matrix relative to the centre). Same name = replaced."""
        name = (str(name or '').strip() or 'New Prefab')[:60]
        items = [i for i in (items or []) if isinstance(i, dict) and i.get('type') in ('object', 'prop')]
        if len(items) < 2:
            return {'error': 'A prefab needs at least two objects'}
        allp = [p for p in (self._p.settings.get('prefabs') or []) if p.get('name') != name]
        allp.append({'name': name, 'items': items})
        self._p.set('prefabs', allp)
        return {'ok': True, 'prefabs': allp}

    @safe
    def prefab_delete(self, name):
        allp = [p for p in (self._p.settings.get('prefabs') or []) if p.get('name') != name]
        self._p.set('prefabs', allp)
        return {'ok': True, 'prefabs': allp}

    # ------------------------------------------------------------ objectives per level
    @safe
    def objectives_get(self, code):
        """Every objective the level can use (objectives.py), with this level's choice."""
        from . import objectives as O
        code = self._slot(code)
        elf = self._p.read(ELF)
        allv = dict(self._p.settings.get('objectives') or {})
        saved = allv.get(code)
        rows = O.catalog_for(elf, code)
        chosen = {r['key']: r for r in (saved or O.default_rows(code))}
        for r in rows:
            c = chosen.get(r['key'])
            r['enabled'] = bool(c)
            r['order'] = c['order'] if c else -1
            for k in ('id', 'need', 'text'):
                if c and c.get(k) is not None:
                    r['my_' + k] = c[k]
        # ids this level's own script counts: an objective from elsewhere on the same id is
        # counted twice
        own_ids = {}
        for k in O.own_list(code):
            for v in O._ids_of(O.BY_KEY[k]):
                own_ids.setdefault(v, O.text_of(elf, k))
        warn = []
        for r in rows:
            if r['enabled'] and not r['own'] and r['ids']:
                lo, hi = r['ids']
                d = (r.get('my_id') - lo) if r.get('my_id') is not None else 0
                hit = sorted({own_ids[v] for v in range(lo + d, hi + d + 1) if v in own_ids})
                if hit:
                    rng = f'{lo + d}-{hi + d}' if hi > lo else f'{lo + d}'
                    warn.append(f'{r["text"]}: Objective {rng} is also used by this level\'s own "{hit[0]}"')
        try:
            used = O.used_bytes({c: v for c, v in allv.items() if c != code} | ({code: saved} if saved else {}))
        except ValueError:
            used = O.DATA_SIZE
        return {'code': code, 'rows': rows, 'customized': saved is not None, 'max': O.MAX_SLOTS,
                'warnings': warn, 'used': used, 'room': O.DATA_SIZE,
                'kill_ids': 'Kills send 0-14, 35-44, 85-149 (100-129 also open doors), EMP 240-244'}

    @safe
    def objectives_set(self, code, rows=None):
        """rows: [{key, order, id?, need?, text?}] of the ticked objectives; None (or the
        level's own list unchanged) = the game's objectives."""
        from . import objectives as O
        code = self._slot(code)
        allv = dict(self._p.settings.get('objectives') or {})
        if rows is None:
            allv.pop(code, None)
        else:
            rows = O.normalize(code, rows)
            if code != MISSION and O.is_default(code, rows):
                allv.pop(code, None)
            else:
                test = dict(allv, **{code: rows})
                O.used_bytes(test)                    # raises when it does not fit
                allv[code] = rows
        self._p.set('objectives', allv)
        return self.objectives_get(code)

    @safe
    def level_music_set(self, code, idx=None):
        """The level's music track (index into levelmods.MUSIC; None = the game's)."""
        from . import levelmods as M
        orig = self._p.read(ELF, original=True)
        if idx is not None and M.music_get(orig, code) == int(idx):
            idx = None
        self._put_elf(M.music_set(self._p.read(ELF), orig, code, idx))
        return {'ok': True, 'modded': self._p.modded_files(), 'settings': self.level_settings(code)}

    @safe
    def level_sky_set(self, code, name=None):
        """Another level's sky dome for this level (a sky model name from levelmods.SKIES,
        '' = no sky, None = the game's own): its objects replace this level's in XX.PCK and
        MPXX.PCK and the level constructor is pointed at its name."""
        from . import levelmods as M
        from . import vkstream
        orig = self._p.read(ELF, original=True)
        if name is not None and name == M.sky_get(orig, code):
            name = None
        if name and name not in M.SKIES:
            return {'error': f'unknown sky {name}'}
        is_env = lambda q: M.ENV_PATH in (q.path or '').replace(chr(92), '/')    # noqa: E731
        for apath, _dp in self._level_arcs(code):
            pcs, tail = vkstream.split(self._p.read(apath))
            idx = [i for i, q in enumerate(pcs) if is_env(q)]
            opcs = vkstream.split(self._p.read(apath, original=True))[0]
            if not idx:
                # none left (1.12-1.14 took them out for "no sky"): they go back where the
                # game's archive has them - after the object that comes before them there
                oi = next((i for i, q in enumerate(opcs) if is_env(q)), None)
                at = len(pcs) - 1
                if oi:
                    prev = (opcs[oi - 1].cls, opcs[oi - 1].path)
                    at = next((i + 1 for i, q in enumerate(pcs) if (q.cls, q.path) == prev), at)
                idx = [at, at - 1]                     # an empty slice at 'at'
            if name is None:
                src = opcs
            elif name == '':
                # no sky: the program asks for none; the sky objects stay in the archive (as
                # they are), so another sky can be picked again later
                src = pcs[idx[0]:idx[-1] + 1] if idx[-1] >= idx[0] else opcs
            else:
                sc = M.SKIES[name][0]
                sp = apath.split('/')[-1]
                sname = (f'MP{sc}.PCK' if sp.upper().startswith('MP') else f'{sc}.PCK')
                src = vkstream.split(self._p.read(f'{sc}/{sname}', original=True))[0]
            new = [q for q in src if is_env(q)]
            if name and not any(q.cls == 'vkModel' for q in new):
                return {'error': f'{name}: not found in {M.SKIES[name][0]}'}
            pcs[idx[0]:max(idx[0], idx[-1] + 1)] = new
            self._put_file(apath, vkstream.join(pcs, tail))
        self._put_elf(M.sky_set(self._p.read(ELF), orig, code, name))
        if code == 'KW1':
            self._sync_mission_sky()
        return {'ok': True, 'modded': self._p.modded_files(), 'settings': self.level_settings(code)}

    @safe
    def level_sun_set(self, code, sun=None):
        """The level's sun light (direction, ambient, diffuse, specular; None = the
        game's), story and 2-player."""
        from . import levelmods as M
        for _a, dp in self._level_arcs(code):
            d = self._p.read(dp)
            if sun is None:
                o = self._p.read(dp, original=True)
                L, L0 = M.sun_offset(d), M.sun_offset(o)
                d = d[:L] + o[L0:L0 + 72] + d[L + 72:]
            else:
                d = M.sun_set(d, sun)
            self._put_file(dp, d)
        return {'ok': True, 'modded': self._p.modded_files(), 'settings': self.level_settings(code)}

    @safe
    def level_weapons_set(self, code, slots=None, ammo=None):
        """The weapons the player has in this level (slots: {gun, missile, emp, rail, oil,
        smoke, flame, tracker, scanner: weapon id or -1}; ammo: {slot: amount or None};
        slots None = the game's). Effects a chosen weapon needs get a count in PFX.TXT and
        their models (<effect>.vk) are copied in from a level that has them."""
        from . import levelmods as M
        from . import props as _props
        from . import vkstream
        orig = self._p.read(ELF, original=True)
        if slots is not None:
            van = dict(zip([k for k, *_r in M.SLOTS], M.VANILLA[code]))
            if {k: int(v) for k, v in slots.items()} == van and not any(v is not None for v in (ammo or {}).values()):
                slots = None
        if slots is not None:
            why = M.weapons_check({k: int(v) for k, v in slots.items()})
            if why:
                return {'error': why}
        nd = M.weapons_set(self._p.read(ELF), orig, code, None if slots is None else {k: int(v) for k, v in slots.items()}, ammo)
        added = []
        if slots is not None:
            need = {}
            for w in slots.values():
                for name, n in M.WEAPON_PFX.get(int(w), []):
                    need[name.lower()] = max(need.get(name.lower(), 0), n)
            for mp in (False, True):
                files = self._p.level_files(code, mp)
                if not files.get('pfx'):
                    continue
                text = self._p.read_text(files['pfx'])
                rows = tables.parse_pfx(text)
                for r in rows:
                    if r['name'].lower() in need and r['count'] <= 0:
                        r['count'] = need[r['name'].lower()]
                self._p.write(files['pfx'], tables.write_pfx(text, rows))
                # the effect models
                arc = [x for x in self._level_arcs(code) if x[0].split('/')[-1].upper().startswith('MP') == mp]
                if not arc:
                    continue
                apath, dpath = arc[0]
                dd, ld = self._p.read(dpath), self._p.read(apath)
                have = {re.split(r'[\\/]', k.lower())[-1] for k in models.models_in(dd)}
                for r in rows:
                    m = r['name'].lower() + '.vk'
                    if r['count'] <= 0 or m in have:
                        continue
                    for c, _n in LEVELS:
                        pre = 'MP' if mp else ''
                        try:
                            sd = self._p.read(f'{c}/{pre}{c}D.PCK', original=True)
                        except FileNotFoundError:
                            continue
                        sm = {re.split(r'[\\/]', k.lower())[-1]: k for k in models.models_in(sd)}
                        if m in sm:
                            dd, ld = _props.import_model(dd, ld, sd, self._p.read(f'{c}/{pre}{c}.PCK', original=True), sm[m])
                            added.append([sm[m], c, 'MP' if mp else 'story'])
                            have.add(m)
                            break
                from . import aitypes
                dd, _moved = aitypes.fix_order(dd, self._p.read(dpath, original=True))
                # the weapons' HUD pictures (story only: the 2-player HUD has its own)
                pcs, tail = vkstream.split(ld)
                for w in (slots.values() if not mp else ()):
                    for t in M.WEAPON_HUD.get(int(w), []):
                        if t.lower() in vkstream.texture_names(pcs):
                            continue
                        for c, _n in LEVELS:
                            try:
                                if vkstream.copy_texture(pcs, self._p.read(f'{c}/{c}.PCK', original=True), t):
                                    added.append([t, c, 'MP' if mp else 'story'])
                                break
                            except KeyError:
                                continue
                ld = vkstream.join(pcs, tail)
                self._put_file(dpath, dd)
                self._put_file(apath, ld)
        self._put_elf(nd)
        return {'ok': True, 'added': added, 'modded': self._p.modded_files(), 'settings': self.level_settings(code)}

    # ------------------------------------------------------------ player car
    def _level_no(self, code):
        if self._p.is_custom(code) or code == MISSION:
            return 0                              # custom levels are the game's level 0
        return [c for c, _n in LEVELS].index(code) + 1

    def _levels(self):
        """The levels to edit: the 14, and the 15th mission when it is on."""
        return list(LEVELS) + [(c['folder'], c.get('title') or (c.get('name') or '').title() or MISSION_NAME)
                               for c in self._p.custom_levels()]

    # ------------------------------------------------------------ custom levels (card 15)
    def _custom_check(self, cl):
        """The levels' texts must fit the program's room (newslot.py raises otherwise)."""
        from . import newslot
        if cl:
            try:
                newslot._build(self._p.read(ELF, original=True), {}, '', cl)
            except AssertionError:
                raise ValueError('The custom levels\' names and briefings do not fit in the game program any more: '
                                 'shorten some texts or delete a level.') from None

    @safe
    def custom_levels_list(self):
        return {'levels': [{'code': c['folder'], 'title': c.get('title') or '', 'name': c.get('name') or ''}
                           for c in self._p.custom_levels()]}

    @safe
    def custom_level_get(self, code):
        """One custom level: its menu card, briefing and name, and the room for each."""
        from . import newslot
        cl = self._p.custom_levels()
        codes = [c['folder'] for c in cl]
        k = codes.index(code)
        m = cl[k]
        out = {'code': code, 'index': k, 'count': len(cl), 'name': m.get('name') or 'NEW MISSION',
               'title': m.get('title') or ''}
        for key, _o, room, d in newslot.TEXTS:
            out[key] = str(15 + k) if key == 'number' else m.get(key, d)
        out['rooms'] = {key: room - 1 for key, _o, room, _d in newslot.TEXTS}
        out['rooms']['name'] = newslot.NAME_ROOM - 1
        return out

    @safe
    def custom_level_add(self, title=''):
        """A new custom level: its own folder (TEST, then T001, T002...), a blank mission on
        a copy of Key West 1, on card 15 (L1/R1 picks it in the game)."""
        from . import newslot
        cl = self._p.custom_levels()
        used = {c['folder'] for c in cl}
        code = MISSION if MISSION not in used else next(f'T{n:03d}' for n in range(1, 1000) if f'T{n:03d}' not in used)
        n = len(cl)
        lvl = {'folder': code, 'title': (title or f'Custom level {n + 1}').strip()[:40],
               'name': (title or f'NEW MISSION {n + 1}').upper()[:newslot.NAME_ROOM - 1]}
        for key, _o, _room, d in newslot.TEXTS:
            lvl[key] = d
        if n:
            lvl['brief5'] = 'L1 / R1: OTHER CUSTOM LEVELS'
        stale = os.path.join(self._p.mods, code)
        back = False
        if os.path.isdir(stale):
            if code == MISSION:                   # a 15th mission removed with 1.17 or older: it comes back as it was
                old = dict(self._p.settings.get('mission15') or {})
                old.pop('enabled', None)
                lvl.update({k: v for k, v in old.items() if k in lvl or k == 'title'})
                back = True
            else:                                 # leftovers: kept aside, never mixed in
                import shutil
                import time
                dst = os.path.join(self._p.root, 'Deleted levels')
                os.makedirs(dst, exist_ok=True)
                shutil.move(stale, os.path.join(dst, f'{code} {time.strftime("%Y-%m-%d %H-%M-%S")} (leftover)'))
        self._custom_check(cl + [lvl])
        self._p.set_custom_levels(cl + [lvl])
        if not back or not self._p.is_modded(f'{code}/OBJECTS.TXT'):
            self._p.write(f'{code}/OBJECTS.TXT', self._blank_mission())
        self._sync_mission_sky()
        first = cl[0]['folder'] if cl else None   # the slot's player car reaches the new level too
        ps = (self._p.settings.get('player_stages') or {}).get(first) if first else None
        if ps:
            from . import playercar
            self.player_car_set(code, playercar.get(self._p.read(ELF), 0) & 3, ps, _one=True)
        self._arc.clear()
        self._types_cache = None
        return {'code': code, 'levels': self.custom_levels_list()['levels'], 'modded': self._p.modded_files()}

    @safe
    def custom_level_set(self, code, texts):
        """A custom level's texts: name (pause/results), title (the Studio's list), card
        lines and briefing (the card number is its place: 15, 16...)."""
        from . import newslot
        cl = self._p.custom_levels()
        k = [c['folder'] for c in cl].index(code)
        for key, v in (texts or {}).items():
            if key == 'title':
                cl[k]['title'] = str(v or '').strip()[:40]
            elif key == 'name' or key in {t[0] for t in newslot.TEXTS if t[0] != 'number'}:
                cl[k][key] = str(v or '')[:newslot.NAME_ROOM - 1 if key == 'name' else 99].upper()
        self._custom_check(cl)
        self._p.set_custom_levels(cl)
        return self.custom_level_get(code)

    @safe
    def custom_level_move(self, code, delta):
        """Its place on card 15 (the first one shows when the menu opens)."""
        cl = self._p.custom_levels()
        k = [c['folder'] for c in cl].index(code)
        j = max(0, min(len(cl) - 1, k + int(delta)))
        cl.insert(j, cl.pop(k))
        self._p.set_custom_levels(cl)
        return self.custom_levels_list()

    @safe
    def custom_level_delete(self, code):
        """Delete a custom level: off the list and the disc; its files go to 'Deleted
        levels' in the workspace (not into the trash of the mod)."""
        import shutil
        import time
        cl = [c for c in self._p.custom_levels() if c['folder'] != code]
        if len(cl) == len(self._p.custom_levels()):
            return {'error': f'{code} is not a custom level'}
        src = os.path.join(self._p.mods, code)
        kept = None
        if os.path.isdir(src):
            dst_dir = os.path.join(self._p.root, 'Deleted levels')
            os.makedirs(dst_dir, exist_ok=True)
            kept = os.path.join(dst_dir, f'{code} {time.strftime("%Y-%m-%d %H-%M-%S")}')
            shutil.move(src, kept)
        self._p.set_custom_levels(cl)
        for key in ('player_stages', 'obj_imports'):
            d = dict(self._p.settings.get(key) or {})
            if d.pop(code, None) is not None:
                self._p.set(key, d)
        if not cl:                                 # no custom level left: the slot's settings go
            for key in ('leveldraw', 'objectives'):
                d = dict(self._p.settings.get(key) or {})
                if d.pop(MISSION, None) is not None:
                    self._p.set(key, d)
        self._arc.clear()
        self._types_cache = None
        if hasattr(self, '_edits'):
            self._edits.clear()
        st = self.state()
        st['kept'] = kept
        return st

    # the older one-mission calls (tests, scripts)
    @safe
    def mission_get(self):
        cl = self._p.custom_levels()
        return dict(self.custom_level_get(cl[0]['folder']), enabled=True) if cl else {'enabled': False}

    @safe
    def mission_set(self, enabled=None, texts=None):
        cl = self._p.custom_levels()
        if enabled and not cl:
            self.custom_level_add('')
            r = self.mission_get()
            r['made_blank'] = True
            return r
        if enabled is False:
            for c in cl:
                self.custom_level_delete(c['folder'])
            return {'enabled': False}
        if texts and cl:
            self.custom_level_set(cl[0]['folder'], texts)
        return self.mission_get()

    def _blank_mission(self):
        """OBJECTS.TXT of a blank mission on the Key West 1 level: the start, then along
        the road a gate with Objective 0 (the primary objective) and the end gate
        (Objective -1). Gates reach from below the road surface (a gate whose bottom is
        above the car does not fire - found in PCSX2)."""
        import math
        from . import aifile
        start = next(b for b in objtxt.parse(self._p.read_text('KW1/OBJECTS.TXT', original=True)).blocks
                     if b.kind == 'StartPos')
        sx, sy, sz = (float(v) for v in start.get('XYZ').split()[:3])
        ai = aifile.parse(self._p.read('KW1/KW1.AI', original=True))
        best = None
        for sg in ai['segments']:
            for ln in sg['lanes']:
                P = [p[:3] for p in ln['points']]
                for i, p in enumerate(P):
                    d = math.hypot(p[0] - sx, p[1] - sy)
                    if best is None or d < best[0]:
                        best = (d, P, i, sg['name'])
        _d, P, i, seg = best
        # walk on along the road (following the links) to the gate distances
        names = {sg['name']: sg for sg in ai['segments']}
        pts = P[i:]
        cur = seg
        while sum(math.dist(pts[k][:2], pts[k + 1][:2]) for k in range(len(pts) - 1)) < 420 and ai['links'].get(cur):
            cur = ai['links'][cur][0]
            pts += names[cur]['lanes'][0]['points'][1:] if cur in names else []
            pts = [p[:3] for p in pts]
            if cur == seg:
                break

        def at(dist):
            acc = 0.0
            for k in range(len(pts) - 1):
                a, b = pts[k], pts[k + 1]
                L = math.dist(a[:2], b[:2])
                if acc + L >= dist and L > 0:
                    t = (dist - acc) / L
                    x, y, z = (a[j] + (b[j] - a[j]) * t for j in range(3))
                    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                    return x, y, z, ux, uy
                acc += L
            a, b = pts[-2], pts[-1]
            L = math.dist(a[:2], b[:2]) or 1
            return b[0], b[1], b[2], (b[0] - a[0]) / L, (b[1] - a[1]) / L
        out = [f'StartPos 0 {{', f'  XYZ {sx:.6f} {sy:.6f} {sz:.6f}', f'  HPR {start.get("HPR")}', '  Enabled 1', '}', '']
        for k, (dist, obj) in enumerate(((300, 0), (400, -1))):
            x, y, z, ux, uy = at(dist)
            lx, ly, rx, ry = x - uy * 25, y + ux * 25, x + uy * 25, y - ux * 25
            out += [f'Waypoint {k} {{', f'  LeftXYZ {lx:.6f} {ly:.6f} {z - 1:.6f}', f'  RightXYZ {rx:.6f} {ry:.6f} {z - 1:.6f}',
                    f'  Objective {obj}', '  Height 8.000000', '  Enabled 1', '}', '']
        return '\n'.join(out)

    def _sync_mission_sky(self):
        """The 15th mission is built by Key West 1's constructor, which names the sky: its
        archives must hold the same sky objects as Key West 1's (a sky missing from the
        archive crashes the level load)."""
        from . import vkstream
        if not self._p.mission_on():
            return False
        from . import levelmods as M
        is_env = lambda q: M.ENV_PATH in (q.path or '').replace(chr(92), '/')    # noqa: E731
        changed = False
        pairs = []
        for c in self._p.custom_codes():
            pairs += [('KW1/KW1.PCK', f'{c}/{c}.PCK'), ('KW1/MPKW1.PCK', f'{c}/MP{c}.PCK')]
        for src, dst in pairs:
            sp = [q for q in vkstream.split(self._p.read(src))[0] if is_env(q)]
            pcs, tail = vkstream.split(self._p.read(dst))
            idx = [i for i, q in enumerate(pcs) if is_env(q)]
            if [(q.cls, q.path) for q in sp] == [(pcs[i].cls, pcs[i].path) for i in idx]:
                continue
            if idx:
                pcs[idx[0]:idx[-1] + 1] = sp
            else:
                pcs[len(pcs) - 1:len(pcs) - 1] = sp
            self._put_file(dst, vkstream.join(pcs, tail))
            changed = True
        return changed

    @safe
    def player_car_get(self, code):
        """The level's spy car and its three stages (start, after the 1st van, after the
        2nd): each the spy car (None) or a vehicle type."""
        from . import playercar
        n = self._level_no(code)
        elf = self._p.read(ELF)
        car = playercar.get(elf, n) & 3
        st = playercar.stages(elf, n)
        saved = (self._p.settings.get('player_stages') or {}).get(code)
        if not saved:                            # chosen with 1.6.1-1.7.1: one vehicle
            pv = (self._p.settings.get('player_vehicles') or {}).get(code)
            saved = [pv, None, None] if pv else [None, None, None]
        vehicles = [v for v in dict.fromkeys(x for x in saved if x)]      # vehicle 1, vehicle 2
        names = [None if k == 0 else (vehicles[k - 1] if k - 1 < len(vehicles) else None) for k in st]
        return {'car': car, 'stages': names, 'effective': playercar.effective(n, car), 'names': playercar.NAMES,
                'default': playercar.effective(n, 0)}

    @safe
    def player_car_set(self, code, car, stages=None, _one=False):
        """The level's spy car (0 = the game's choice, 1 = the original G-6155, 2 = the
        type-2 car) and what the player drives in each stage: [start, after the 1st weapons
        van, after the 2nd (and later)], each None (the spy car) or a vehicle type; at most
        two different vehicles. The models are copied into the level as needed."""
        from . import aitypes, playercar, vkstream
        car = int(car)
        stages = ((list(stages) if stages else []) + [None, None, None])[:3]
        n = self._level_no(code)
        vehicles = list(dict.fromkeys(x for x in stages if x))
        if len(vehicles) > 2:
            return {'error': 'At most two different vehicles per level (the spy car can always be used)'}
        bt = aitypes.bot_types(self._p.read(ELF))
        for v in vehicles:
            if v not in bt or v in aitypes.NOT_ON_DISC:
                return {'error': f'{v} has no model on the disc'}
        copied = []
        names = self._p.list_dir(code)
        spy = playercar.effective(n, car)
        src = playercar.SOURCE_LEVEL[spy]
        model, extra, mp_model = playercar.CAR_MODELS[spy]
        for mp in (False, True):                 # the spy car (story and 2-player)
            pre = 'MP' if mp else ''
            dname, tname = f'{pre}{code}D.PCK', f'{pre}{code}.PCK'
            if dname not in names or tname not in names:
                continue
            sd = self._p.read(f'{src}/{pre}{src}D.PCK')
            st = self._p.read(f'{src}/{pre}{src}.PCK')
            dd, dt = self._p.read(f'{code}/{dname}'), self._p.read(f'{code}/{tname}')
            have_src = {(p.path or '').replace(chr(92), '/').split('/')[-1].lower() for p in vkstream.split(sd)[0]}
            nd, nt, cop = aitypes.import_type(dd, dt, sd, st, mp_model if mp else model,
                                              [e for e in extra if e.lower() in have_src])
            if cop:
                self._store_archive(f'{code}/{dname}', nd)
                self._store_archive(f'{code}/{tname}', nt)
                copied += [f'{dname}: {c}' for c in cop]
        # the vehicles: copied in (if the level lacks them) and again under the names the
        # disguise loader reads (vehicle 1: player.vk ..., vehicle 2: player2.vk ...)
        if vehicles:
            copied += [f'{t} from {sl}' for t, sl in self._ensure_ai_types(code, False, set(vehicles))]
            dpath = f'{code}/{code}D.PCK'
            dd = self._p.read(dpath)
            for i, v in enumerate(vehicles):
                dd = aitypes.add_player_vehicle(dd, bt[v]['model'], playercar.VEH_NAMES[i])
            self._store_archive(dpath, dd)
        codes = tuple(0 if x is None else vehicles.index(x) + 1 for x in stages)
        ps = dict(self._p.settings.get('player_stages') or {})
        ps[code] = stages if vehicles else None
        self._p.set('player_stages', {k: v for k, v in ps.items() if v})
        elf = self._p.read(ELF)
        orig = self._p.read(ELF, original=True)
        new = playercar.set_level(elf, orig, n, car, codes)
        if new != elf:
            if new == orig:
                self._p.revert(ELF)
            else:
                self._p.write(ELF, new)
        self._arc.clear()
        if hasattr(self, '_edits'):
            self._edits.clear()
        if self._p.is_custom(code) and not _one:  # the other custom levels share level 0's choice
            for other in self._p.custom_codes():
                if other != code:
                    o = self.player_car_set(other, car, stages, _one=True)
                    copied += [f'{other}: {c}' for c in (o.get('copied') or [])]
        r = self.player_car_get(code)
        r['copied'] = copied
        r['modded'] = self._p.modded_files()
        return r

    @safe
    def ai_lines(self, code):
        """The level's AI road graph for the 3D editor: segments (name, type, densities,
        road width, next segments, lanes with their points), the names the game program
        needs, and the free lines of the spline bank (shown, not edited)."""
        from . import aifile
        path = self._p.level_files(code, False)['ai']
        if not path:
            return {'error': f'{code} has no AI file'}
        ai = aifile.parse(self._p.read(path))
        req = aifile.required_names(self._p.read(ELF, original=True), aifile.parse(self._p.read(path, original=True)), code)
        r = aifile.to_client(ai, req)
        r['why'] = {n: w for n, w in aifile.needed(code).items() if n in req}
        r['bank'] = [[[round(p[0], 1), round(p[1], 1), round(p[2], 1)] for p in pts]
                     for name, pts in track.splines(ai['bank'])]
        r['modded'] = self._p.is_modded(path)
        return r

    @safe
    def ai_save(self, code, segments):
        """Write the edited road graph (see aifile.from_client). Revert level puts the
        original back."""
        from . import aifile
        path = self._p.level_files(code, False)['ai']
        cur = aifile.parse(self._p.read(path))
        req = aifile.required_names(self._p.read(ELF, original=True), aifile.parse(self._p.read(path, original=True)), code)
        data = aifile.from_client(cur, segments, req)
        if data == self._p.read(path, original=True):
            self._p.revert(path)
        else:
            self._p.write(path, data)
        r = self.ai_lines(code)
        r['modded_files'] = self._p.modded_files()
        return r

    @safe
    def ai_delete(self, code, names, handover=False):
        """Delete road segments by name (with the links to them). Segments the game
        program looks up for this level are skipped, or with handover=True deleted too:
        each one's name goes to the nearest segment that stays (not itself needed), as the
        AI lines editor does when you pick the segment by hand."""
        from . import aifile
        path = self._p.level_files(code, False)['ai']
        cur = aifile.parse(self._p.read(path))
        req = aifile.required_names(self._p.read(ELF, original=True), aifile.parse(self._p.read(path, original=True)), code)
        names = set(names)
        needed = sorted(n for n in names if n in req)
        segs = aifile.to_client(cur, req)['segments']
        handed = {}
        if handover and needed:
            def pts(sg):
                P = [p for ln in sg['lanes'] for p in ln['points']]
                return np.array(P, np.float64) if P else np.zeros((0, 3))
            for n in needed:
                gone = next((sg for sg in segs if sg['name'] == n), None)
                cands = [sg for sg in segs if sg['name'] not in names and sg['name'] not in req
                         and sg['name'] not in handed.values() and len(pts(sg))]
                if gone is None or not cands:
                    continue
                G = pts(gone)
                if not len(G):
                    continue
                def dist(sg):
                    C = pts(sg)
                    return float(np.min(((G[:, None, :2] - C[None, :, :2]) ** 2).sum(2)))
                t = min(cands, key=dist)
                handed[n] = t['name']
        skipped = [n for n in needed if n not in handed]
        drop = names - set(skipped)
        # the segment taking a name over: renamed, its lines rebuilt under that name, and the
        # links that pointed at it follow (as ailines.js handOver does)
        ren = {old: new for new, old in handed.items()}
        out = []
        for sg in segs:
            if sg['name'] in drop:
                continue
            if sg['name'] in ren:
                sg = dict(sg, name=ren[sg['name']], changed=True, required=True,
                          rebound=len(sg['lanes']) == 1,
                          lanes=[dict(ln, name='') for ln in sg['lanes']])
            out.append(sg)
        for sg in out:     # links to deleted segments go; links to a renamed one follow it
            sg['next'] = list(dict.fromkeys(ren.get(n, n) for n in sg['next'] if n not in drop))
        r = self.ai_save(code, out)
        if isinstance(r, dict) and not r.get('error'):
            r['deleted'], r['skipped'] = sorted(drop & {s['name'] for s in cur['segments']}), skipped
            r['handed'] = [[n, t] for n, t in handed.items()]
        return r

    @safe
    def ai_snap(self, code, x, y, z, use3d=False):
        """The nearest point on the level's AI lines to (x, y, z): position, the heading
        an object there faces when it drives along the line (HPR h = atan2(-dx, dy) in
        degrees, checked against the shipped enemies), the segment and its distance.
        A placed enemy joins the segment nearest it; this puts it right on the line.
        use3d: measured in 3D like the game does for triggers (ShPathSegment::XYZtoPosition:
        every TrigXYZ of AI/Target/Weapon/Pfx/Plane blocks is moved onto the nearest lane
        point and fires only when the player, on that segment, passes it)."""
        from . import aifile
        path = self._p.level_files(code, False)['ai']
        ai = aifile.parse(self._p.read(path))
        best = None
        q = np.array([float(x), float(y), float(z)])
        for sg in ai['segments']:
            for ln in sg['lanes']:
                P = np.array([p[:3] for p in ln['points']], np.float64)
                if len(P) < 2:
                    continue
                A, B = P[:-1], P[1:]
                AB = B - A
                k = 3 if use3d else 2
                L2 = np.maximum((AB[:, :k] ** 2).sum(1), 1e-9)
                t = np.clip(((q[:k] - A[:, :k]) * AB[:, :k]).sum(1) / L2, 0, 1)
                C = A + AB * t[:, None]
                dist = np.sqrt(((C[:, :k] - q[:k]) ** 2).sum(1))
                i = int(np.argmin(dist))
                if best is None or dist[i] < best[0]:
                    best = (float(dist[i]), C[i], AB[i], sg['name'], ln['name'])
        if best is None:
            return {'error': 'This level has no AI lines'}
        d, c, ab, seg, lane = best
        h = float(np.degrees(np.arctan2(-ab[0], ab[1])))
        return {'xyz': [round(float(v), 6) for v in c], 'h': round(h, 6), 'segment': seg, 'lane': lane,
                'distance': round(d, 2)}

    @safe
    def ai_export_obj(self, code):
        """The AI driving lines as an OBJ of polylines for Blender (aifile.to_obj)."""
        import webview
        from . import aifile
        path = self._p.level_files(code, False)['ai']
        r = self._file_dialog(webview.FileDialog.SAVE, save_filename=f'{code}_ai_lines.obj',
                              file_types=('Wavefront OBJ (*.obj)',))
        if not r:
            return {'cancelled': True}
        out = r if isinstance(r, str) else r[0]
        ai = aifile.parse(self._p.read(path))
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(aifile.to_obj(ai))
        return {'saved': out, 'lines': sum(len(s['lanes']) for s in ai['segments'])}

    @safe
    def ai_import_obj(self, code, replace=False, obj_path=None):
        """Lines back from Blender (aifile.from_obj): matching names replace a segment's
        line, new objects become new segments; points dropped onto the road. Saved at once."""
        from . import aifile
        if not obj_path:
            import webview
            r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Wavefront OBJ (*.obj)',))
            if not r:
                return {'cancelled': True}
            obj_path = r if isinstance(r, str) else r[0]
        with open(obj_path, encoding='utf-8', errors='replace') as f:
            text = f.read()
        path = self._p.level_files(code, False)['ai']
        cur = aifile.parse(self._p.read(path))
        req = aifile.required_names(self._p.read(ELF, original=True), aifile.parse(self._p.read(path, original=True)), code)
        ground = aifile.Ground(self._p.read(self._level_pck(code, False)))
        segs, rep = aifile.from_obj(text, cur, req, ground, bool(replace))
        if not rep['updated'] and not rep['added']:
            return {'error': 'No lines found in that file (an OBJ with edges or polylines, one object per line)'}
        r = self.ai_save(code, segs)
        if isinstance(r, dict) and not r.get('error'):
            r['report'] = rep
        return r

    @safe
    def level_size(self, code):
        """How big the level is now compared with the shipped one (1 = original), read
        from the length of its first AI driving line (the .AI file is always resized)."""
        from . import levelscale
        ai = next((n for n in self._p.list_dir(code) if n.upper() == f'{code}.AI'), None)
        if not ai or not self._p.is_modded(f'{code}/{ai}'):
            return 1.0
        a = levelscale.first_length(self._p.read(f'{code}/{ai}'))
        o = levelscale.first_length(self._p.read(f'{code}/{ai}', original=True))
        return round(a / o, 3) if a and o else 1.0

    def level_scale(self, code, size, include_mp=True):
        """Resize the whole level to `size` times the shipped size (2 = twice as big),
        about its start position (see levelscale.py). Resizing again sets a new size; it
        does not stack on the current one."""
        from . import levelscale
        target = float(size)
        if not 0.2 <= target <= 10:
            return {'error': 'Use a size between 0.2 and 10'}
        cur = self.level_size(code)
        f = target / cur
        if abs(f - 1) < 1e-4:
            return {'error': f'The level is already x{target:g}'}
        files = self._p.level_files(code, False)
        start = next((b for b in objtxt.parse(self._p.read_text(files['objects'])).blocks if b.kind == 'StartPos'), None)
        pivot = [float(x) for x in start.get('XYZ').split()[:3]] if start else [0.0, 0.0, 0.0]
        report = []
        if code in pgcode.LEVEL_CLASS:
            # the Proving Grounds keep target/barrel positions in the program: scale those
            # too, about the world origin (the numbers there are absolute)
            pivot = [0.0, 0.0, 0.0]
            nd, n = pgcode.scale(self._p.read(ELF), pgcode.LEVEL_CLASS[code], f, self._p.read(ELF, original=True))
            self._p.write(ELF, nd)
            report.append(f'game program: {n} target/barrel positions')
        modes = [False, True] if include_mp else [False]
        names = self._p.list_dir(code)
        for mp in modes:
            fl = self._p.level_files(code, mp)
            if mp and not fl['objects']:
                continue
            lpath = self._level_pck(code, mp)
            nd, nmesh, nw = levelscale.scale_world(self._p.read(lpath), f, pivot)
            self._store_archive(lpath, nd)
            if hasattr(self, '_edits'):
                self._edits.pop(lpath.upper(), None)
            dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
            if dpath.split('/')[1] in names:
                dd, nprops = levelscale.scale_props(self._p.read(dpath), f, pivot)
                self._store_archive(dpath, dd)
            else:
                nprops = 0
            self._p.write(fl['objects'], levelscale.scale_objects(self._p.read_text(fl['objects']), f, pivot))
            report.append(f'{"2-player" if mp else "story"}: {nmesh} surfaces, {nw} water bodies, {nprops} props, objects')
        for name in names:
            u = name.upper()
            if u.endswith('.AI'):
                nd, n = levelscale.scale_ai(self._p.read(f'{code}/{name}'), f, pivot)
                self._p.write(f'{code}/{name}', nd)
                report.append(f'{name}: {n} track splines')
            elif u.endswith('.WTR'):
                nd, n = levelscale.scale_water(self._p.read(f'{code}/{name}'), f, pivot)
                self._p.write(f'{code}/{name}', nd)
                report.append(f'{name}: {n} water bodies')
        self._cat = {}
        return {'ok': True, 'pivot': pivot, 'report': report, 'size': target, 'modded': self._p.modded_files()}

    # ------------------------------------------------------------ damage / targets
    @safe
    def damage_load(self):
        d = tables.parse_damage(self._p.read_text('DATA/DAMAGE.TXT'))
        d['original'] = tables.parse_damage(self._p.read_text('DATA/DAMAGE.TXT', original=True))['rows']
        d['modded'] = self._p.is_modded('DATA/DAMAGE.TXT')
        return d

    @safe
    def damage_save(self, rows):
        t = self._p.read_text('DATA/DAMAGE.TXT')
        self._p.write('DATA/DAMAGE.TXT', tables.write_damage(t, rows))
        return self.damage_load()

    @safe
    def targets_load(self):
        return {'blocks': tables.parse_targets(self._p.read_text('DATA/TARGET.TXT')),
                'modded': self._p.is_modded('DATA/TARGET.TXT')}

    @safe
    def targets_save(self, blocks):
        t = self._p.read_text('DATA/TARGET.TXT')
        self._p.write('DATA/TARGET.TXT', tables.write_targets(t, blocks))
        return self.targets_load()

    # ------------------------------------------------------------ textures
    def _archive(self, path):
        key = path.upper()
        if key not in self._arc:
            d = self._p.read(path)
            ts, bad = texture.textures(d)
            self._arc[key] = (d, ts)
        return self._arc[key]

    # ------------------------------------------------------------ 3D world
    def _level_pck(self, code, mp):
        names = self._p.list_dir(code)
        want = (f'MP{code}.PCK' if mp else f'{code}.PCK').upper()
        if want not in names:
            raise FileNotFoundError(f'{code}/{want} not on the disc')
        return f'{code}/{want}'

    def _edit(self, path):
        """LevelEdit session for a level archive (kept while its bytes are current)."""
        if not hasattr(self, '_edits'):
            self._edits = {}
        d, ts = self._archive(path)
        e = self._edits.get(path.upper())
        if e is None or e.data != d:
            e = leveledit.LevelEdit(d)
            self._edits[path.upper()] = e
        return e

    def _store_archive(self, path, nd):
        self._p.write(path, nd)
        self._arc.pop(path.upper(), None)
        # a Proving Grounds level whose road changed: the program must skip a target or
        # barrel with no road under it instead of quitting (pgcode.nohit_patch)
        code = path.split('/')[0].upper()
        if code in pgcode.LEVEL_CLASS and path.upper() in (f'{code}/{code}.PCK', f'{code}/MP{code}.PCK'):
            elf = self._p.read(ELF)
            if not pgcode.nohit_patched(elf, code):
                self._p.write(ELF, pgcode.nohit_patch(elf, code)[0])

    def _tex_images(self, d, ts, wanted, out_imgs, out_alpha):
        byname = {}
        for t in ts:
            byname.setdefault(typemodels.base(t.name).lower(), t)
        for tn in wanted:
            k = typemodels.base(tn).lower()
            if k in byname and k not in out_imgs:
                im = texture.to_image(d, byname[k])
                im.thumbnail((256, 256))
                bio = io.BytesIO()
                im.save(bio, 'WEBP', quality=85, method=4)
                out_imgs[k] = 'data:image/webp;base64,' + base64.b64encode(bio.getvalue()).decode()
                if im.getextrema()[3][0] < 200:
                    a = np.asarray(im.getchannel('A'))
                    soft = ((a > 24) & (a < 230)).mean()
                    out_alpha[k] = 'blend' if soft > 0.15 else 'cut'

    @safe
    def level_geometry(self, code, mp=False):
        path = self._level_pck(code, mp)
        e = self._edit(path)
        d, ts = self._archive(path)
        by_mat = {}
        lo = np.array([1e9] * 3); hi = -lo
        for i, (gi, mi) in enumerate(e.ids):
            m = e.track.groups[gi].meshes[mi]
            by_mat.setdefault(m.mat, []).append(i)
        groups = []
        for mat, ids in sorted(by_mat.items()):
            vs = [e.mesh(i).v for i in ids]
            v = np.concatenate(vs)
            idx, ranges, k = [], [], 0
            for i, vv in zip(ids, vs):
                idx += world.strip_indices(e.mesh(i).lens, k)
                ranges.append([i, k, len(vv), 1 if e.mesh(i).collide else 0])
                k += len(vv)
            pos = np.ascontiguousarray(v['p'], dtype='<f4')
            lo = np.minimum(lo, pos.min(0)); hi = np.maximum(hi, pos.max(0))
            col = np.minimum(v['c'].astype(np.uint16) * 2, 255).astype(np.uint8)
            groups.append({'mat': int(mat),
                           'pos': base64.b64encode(pos.tobytes()).decode(),
                           'uv': base64.b64encode(np.ascontiguousarray(v['uv'], dtype='<f4').tobytes()).decode(),
                           'col': base64.b64encode(np.ascontiguousarray(col).tobytes()).decode(),
                           'idx': base64.b64encode(np.array(idx, dtype='<u4').tobytes()).decode(),
                           'meshes': ranges})
        imgs, alpha = {}, {}
        mats = e.materials()
        self._tex_images(d, ts, [m['textures'][0] for m in mats if m['textures']], imgs, alpha)
        return {'materials': mats, 'groups': groups, 'bounds': [lo.tolist(), hi.tolist()],
                'nverts': int(sum(len(e.mesh(i).v) for i in range(len(e.ids)))), 'nmeshes': len(e.ids),
                'sun': self._level_sun(code, mp), 'textures': imgs, 'alpha': alpha, 'path': path, 'modded': self._p.is_modded(path),
                'surfaces': {str(k): v for k, v in leveledit.SURFACES.items()},
                'undo': len(e.undo), 'redo': len(e.redo),
                'size': len(d), 'orig_size': self._orig_size(path)}

    def _orig_size(self, path):
        """The disc file's size; the 15th mission's files are not on the disc: the size of
        the Key West 1 file they start from."""
        ent = self._p.iso().get(path) or self._p.iso().get(self._p._mission_base(path) or path)
        return ent.size if ent else len(self._p.read(path, original=True))

    @safe
    def _level_sun(self, code, mp=False):
        """The level's sun (levelmods.sun_get of its D archive), or None."""
        from . import levelmods
        try:
            return levelmods.sun_get(self._p.read(f'{code}/{"MP" if mp else ""}{code}D.PCK'))
        except (ValueError, FileNotFoundError, KeyError):
            return None

    def world_edit(self, code, mp, op, args):
        """One editing operation on the level geometry; the archive is saved."""
        path = self._level_pck(code, mp)
        e = self._edit(path)
        a = args or {}
        ids = [int(i) for i in a.get('ids', [])]
        if op == 'transform':
            nd = e.transform(ids, a['matrix'])
        elif op == 'delete':
            nd = e.delete(ids)
        elif op == 'duplicate':
            nd = e.duplicate(ids, a.get('offset', (0, 0, 0)))
        elif op == 'material':
            nd = e.set_material(ids, int(a['mat']))
        elif op == 'collision':
            nd = e.set_collision(ids, int(a['surface']))
        elif op == 'shape':
            refs = [self._p.read(self._level_pck(c, False)) for c in ('EN2', 'FR1', 'GE1')]
            nd = e.add_shape(a['kind'], a['matrix'], a['size'], int(a.get('surface', -2)), refs,
                             a.get('material'))
        elif op == 'paste':
            src = self._p.read(self._level_pck(a['code'], bool(a.get('mp'))))
            nd = e.paste(src, [int(i) for i in a['src_ids']], a.get('matrix'))
        elif op == 'place_model':
            md = self._p.read(f"{a['code']}/{a['code']}D.PCK")
            td = self._p.read(self._level_pck(a['code'], False))
            nd = e.place_model(md, a['model'], td, a['matrix'], int(a.get('surface', 0)),
                               bool(a.get('collide', True)))
        elif op == 'rebuild':
            nd = e.rebuild_collision()
        elif op == 'sun_light':
            nd = e.sun_light(self._level_sun(code, mp), ids or None)
        elif op == 'undo':
            nd = e.do_undo()
        elif op == 'redo':
            nd = e.do_redo()
        else:
            return {'error': f'unknown edit {op}'}
        self._store_archive(path, nd)
        res = {'ok': True, 'undo': len(e.undo), 'redo': len(e.redo), 'nmeshes': len(e.ids),
               'ids': e.last_ids, 'modded': self._p.modded_files()}
        warn = self._pg_drop_warning(code, nd)
        if warn:
            res['warning'] = warn
        return res

    def _pg_drop_warning(self, code, level_pck):
        """Proving Grounds: the game drops targets and barrels onto the road at fixed spots
        and quits to the PS2 menu when one has no road under it (pgcode.check_drops)."""
        if code not in pgcode.LEVEL_CLASS:
            return None
        try:
            r = pgcode.check_drops(level_pck, self._p.read(ELF), code)
        except Exception:      # noqa: BLE001
            return None
        if not r['missed']:
            return None
        where = ', '.join(f'{k} ({x:.0f}, {y:.0f})' for k, x, y in r['missed'][:4])
        more = f' and {len(r["missed"]) - 4} more' if len(r['missed']) > 4 else ''
        if pgcode.nohit_patched(self._p.read(ELF), code):
            return (f'{code}: the game places its targets and barrels on the road at fixed spots, and '
                    f'{len(r["missed"])} of them now have no road under them ({where}{more}). They will be '
                    'left out in game (the level still loads). Undo (Ctrl+Z) to keep them.')
        return (f'{code} would not load: the game drops its targets and barrels onto the road at fixed '
                f'spots, and {len(r["missed"])} of them now have no road under them ({where}{more}). '
                'The game quits to the PS2 menu when that happens. Undo (Ctrl+Z), or leave road under those spots.')

    # ------------------------------------------------------------ models / props / water
    def _model_pack(self, d, ob):
        r = models.read_model(d, ob)
        if r is None:
            return None
        parts = []
        scroll = models.uv_scroll(d[ob.start:ob.end])
        for p in r['parts']:
            M = np.asarray(p['m'], np.float64)
            P = np.c_[p['v']['p'].astype(np.float64), np.ones(len(p['v']))] @ M
            N = p['v']['n'][:, :3].astype(np.float64) @ M[:3, :3]
            N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-6)
            parts.append({'pos': base64.b64encode(P[:, :3].astype('<f4').tobytes()).decode(),
                          'nrm': base64.b64encode(N.astype('<f4').tobytes()).decode(),
                          'uv': base64.b64encode(np.ascontiguousarray(p['v']['uv'], '<f4').tobytes()).decode(),
                          'idx': base64.b64encode(np.array(models.strip_tris(p['lens']), '<u4').tobytes()).decode(),
                          'tex': typemodels.base(p['tex']).lower() if p['tex'] else ''})
            sc = scroll.get(parts[-1]['tex'])
            if sc:
                parts[-1]['scroll'] = sc
        return {'parts': parts, 'refs': r['refs']}

    def _prop_instances(self, dpath, dd=None, ms=None):
        """The props the level's *_ext models place: model, matrix, the _ext model, where
        the matrix sits (moff), render flags, and 'added' (not at a model + position the
        shipped level has: added from the Library, duplicated or moved)."""
        from collections import Counter
        if dd is None:
            dd = self._p.read(dpath)
        if ms is None:
            ms = models.models_in(dd)
        shipped_refs = Counter()
        try:
            od = self._p.read(dpath, original=True)
            for n0, ob0 in models.models_in(od).items():
                if n0.lower().endswith('_ext.vk'):
                    r0 = models.read_model(od, ob0)
                    for ref in (r0['refs'] if r0 else []):
                        shipped_refs[(ref['name'].lower(), tuple(round(float(v), 2) for v in np.ravel(ref['m'])[12:15]))] += 1
        except Exception:      # noqa: BLE001
            pass
        instances = []
        for n, ob in ms.items():
            if n.lower().endswith('_ext.vk'):
                r = models.read_model(dd, ob)
                for ref in (r['refs'] if r else []):     # flags are render bits; every ref is drawn
                    key = (ref['name'].lower(), tuple(round(float(v), 2) for v in np.ravel(ref['m'])[12:15]))
                    added = shipped_refs[key] <= 0
                    if not added:
                        shipped_refs[key] -= 1
                    instances.append({'model': ref['name'], 'm': ref['m'], 'ext': n, 'moff': ref['moff'],
                                      'twin': None, 'flags': ref['flags'], 'added': added})
        return instances

    @safe
    def level_extras(self, code, mp=False):
        """For the Objects list: the level's props (model, position, added) and AI road
        segments (name, middle point, needed by the game) - light, no model data."""
        from . import aifile
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        props = [{'model': re.split(r'[\\/]', i['model'])[-1], 'xyz': [round(float(v), 2) for v in np.ravel(i['m'])[12:15]],
                  'added': i['added'], 'moff': i['moff']} for i in self._prop_instances(dpath)]
        ai = []
        path = self._p.level_files(code, mp)['ai']
        if path:
            cur = aifile.parse(self._p.read(path))
            req = set(aifile.required_names(self._p.read(ELF, original=True),
                                            aifile.parse(self._p.read(path, original=True)), code))
            for sg in cur['segments']:
                P = sg['lanes'][0]['points'] if sg['lanes'] else []
                mid = [round(v, 2) for v in P[len(P) // 2][:3]] if P else [0, 0, 0]
                ai.append({'name': sg['name'], 'xyz': mid, 'type': sg['type'], 'required': sg['name'] in req,
                           'points': [[round(p[0], 1), round(p[1], 1)] for p in P[::max(1, len(P) // 40)]] + ([[round(P[-1][0], 1), round(P[-1][1], 1)]] if P else [])})
        return {'props': props, 'ai': ai}

    @safe
    def level_models(self, code, mp=False):
        """Models of the level's XXD.PCK, which model each object Type uses, and the
        prop instances placed by the *_ext models."""
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        dd = self._p.read(dpath)
        lpath = self._level_pck(code, mp)
        ld, lts = self._archive(lpath)
        ms = models.models_in(dd)
        files = self._p.level_files(code, mp)
        tm = typemodels.target_models(self._p.read_text('DATA/TARGET.TXT'))
        types = {}
        for b in objtxt.parse(self._p.read_text(files['objects'])).blocks:
            t = b.get('Type')
            if t and b.kind in ('AI', 'Target', 'Plane', 'Weapon') and (b.kind, t) not in types:
                types[(b.kind, t)] = typemodels.resolve(t, b.kind, list(ms), tm)
        need = {n for v in types.values() for n in v}
        out_models = {}
        instances = self._prop_instances(dpath, dd, ms)
        need |= {i['model'] for i in instances}
        for n in need:
            if n in ms:
                pk = self._model_pack(dd, ms[n])
                if pk and pk['parts']:
                    out_models[n] = pk
        # sky dome: the vkModel inside the level's world archive (none when "No sky" is picked)
        try:
            from . import levelmods as _lm
            no_sky = _lm.sky_get(self._p.read(ELF), 'KW1' if self._p.is_custom(code) else code) == ''
        except Exception:      # noqa: BLE001
            no_sky = False
        for ob in ([] if no_sky else vk.objects(ld)):
            if ob.cls == 'vkModel':
                sky = self._model_pack(ld, ob)
                if sky and sky['parts']:
                    out_models['__sky__'] = sky
                break
        imgs, alpha = {}, {}
        self._tex_images(ld, lts, [p['tex'] for m in out_models.values() for p in m['parts'] if p['tex']], imgs, alpha)
        return {'models': out_models, 'types': {f'{k}|{t}': v for (k, t), v in types.items()},
                'instances': instances, 'textures': imgs, 'alpha': alpha, 'sky': '__sky__' in out_models,
                'sky_rot': self._draw_of(code)['sky_rot']}

    @safe
    def prop_transform(self, code, mp, moff, twin, matrix):
        """Apply a world-space change W (row-vector 4x4) to a placed prop (vkModelRef
        matrix, written in place in XXD.PCK). twin: an optional second ref given the mirrored change."""
        import struct as _st
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        d = bytearray(self._p.read(dpath))
        W = np.asarray(matrix, np.float64).reshape(4, 4)
        S = np.diag([1.0, 1.0, -1.0, 1.0])
        for off, Wk in ((int(moff), W), (int(twin) if twin is not None else None, S @ W @ S)):
            if off is None:
                continue
            cur = np.array(_st.unpack_from('<16f', d, off), np.float64).reshape(4, 4)
            new = cur @ Wk
            _st.pack_into('<16f', d, off, *new.astype(np.float32).ravel().tolist())
        self._p.write(dpath, bytes(d))
        return {'ok': True, 'modded': self._p.modded_files()}

    @safe
    def prop_transform_many(self, code, mp, items):
        """prop_transform for several props in one write: items = [[moff, twin, matrix], ...],
        each with its own world-space change (a group moved, turned or scaled together)."""
        import struct as _st
        dpath = f'{code}/{"MP" if mp else ""}{code}D.PCK'
        d = bytearray(self._p.read(dpath))
        S = np.diag([1.0, 1.0, -1.0, 1.0])
        for moff, twin, matrix in items:
            W = np.asarray(matrix, np.float64).reshape(4, 4)
            for off, Wk in ((int(moff), W), (int(twin) if twin is not None else None, S @ W @ S)):
                if off is None:
                    continue
                cur = np.array(_st.unpack_from('<16f', d, off), np.float64).reshape(4, 4)
                _st.pack_into('<16f', d, off, *(cur @ Wk).astype(np.float32).ravel().tolist())
        self._p.write(dpath, bytes(d))
        return {'ok': True, 'n': len(items), 'modded': self._p.modded_files()}

    @safe
    def level_water(self, code, mp=False):
        names = self._p.list_dir(code)
        wtr = next((n for n in names if n.upper() == f'{code}.WTR'), None)
        if not wtr:
            return {'bodies': [], 'path': None}
        d = self._p.read(f'{code}/{wtr}')
        out = []
        for w in water.parse(d):
            out.append({'W': w['W'], 'H': w['H'], 'color': w['color'], 'm': w['m'],
                        'mask': base64.b64encode(w['mask'].tobytes()).decode()})
        return {'bodies': out, 'path': f'{code}/{wtr}', 'cell': water.CELL,
                'modded': self._p.is_modded(f'{code}/{wtr}')}

    @safe
    def water_save(self, code, index, mask_b64, W=None, H=None, m=None):
        """One water body's cells; with W/H/m the body's grid was grown (water.set_body)."""
        res = self.level_water(code)
        path = res['path']
        d = self._p.read(path)
        mask = np.frombuffer(base64.b64decode(mask_b64), np.uint8)
        if W is not None:
            if int(W) * int(H) != len(mask) or len(m) != 16:
                return {'error': 'water grid size does not match its cells'}
            self._p.write(path, water.set_body(d, int(index), W, H, m, mask))
        else:
            self._p.write(path, water.set_mask(d, int(index), mask))
        return {'ok': True, 'modded': self._p.modded_files()}

    # ------------------------------------------------------------ library
    @safe
    def library(self):
        """Every model with geometry in every level (cached), for placing anywhere."""
        if getattr(self, '_lib', None) is None:
            items = []
            # how often each model is placed as a prop (in any level's _ext lists), and
            # which models are vehicles (the program's vehicle table)
            prop_uses = {}
            vehicle_models = set()
            try:
                from . import aitypes
                for rec in aitypes.bot_types(self._p.read('SLUS_200.56')).values():
                    vehicle_models.add(rec['model'].lower())
            except Exception:      # noqa: BLE001
                pass
            for code, name in LEVELS:
                try:
                    dd = self._p.read(f'{code}/{code}D.PCK')
                except FileNotFoundError:
                    continue
                for n, ob in models.models_in(dd).items():
                    if n.lower().endswith('_ext.vk'):
                        r = models.read_model(dd, ob)
                        for ref in (r['refs'] if r else []):
                            k = typemodels.base(ref['name']).lower()
                            prop_uses[k] = prop_uses.get(k, 0) + 1
            for code, name in LEVELS:
                try:
                    dd = self._p.read(f'{code}/{code}D.PCK')
                except FileNotFoundError:
                    continue
                for n, ob in models.models_in(dd).items():
                    if n.lower().endswith('_ext.vk'):
                        continue
                    r = models.read_model(dd, ob)
                    if not r or not r['parts']:
                        continue
                    nv = sum(len(p['v']) for p in r['parts'])
                    P = np.concatenate([(np.c_[p['v']['p'], np.ones(len(p['v']))] @ np.asarray(p['m']))[:, :3] for p in r['parts']])
                    base = typemodels.base(n).lower()
                    stem = base[:-3] if base.endswith('.vk') else base
                    vehicle = base in vehicle_models or any(stem.endswith(sfx) and stem[:-len(sfx)] + '.vk' in vehicle_models
                                                            for sfx in ('_wheels', '_wheels_blur', '_pieces'))
                    items.append({'code': code, 'level': name, 'model': n, 'name': typemodels.base(n),
                                  'verts': int(nv), 'size': (P.max(0) - P.min(0)).round(2).tolist(),
                                  'prop_uses': prop_uses.get(base, 0), 'vehicle': vehicle})
            self._lib = items
        return {'items': self._lib}

    @safe
    def library_model(self, code, model):
        dd = self._p.read(f'{code}/{code}D.PCK')
        ms = models.models_in(dd)
        pk = self._model_pack(dd, ms[model])
        ld, lts = self._archive(self._level_pck(code, False))
        imgs, alpha = {}, {}
        self._tex_images(ld, lts, [p['tex'] for p in pk['parts'] if p['tex']], imgs, alpha)
        pk['textures'], pk['alpha'] = imgs, alpha
        return pk

    @safe
    def stealth_get(self, code, mp=False):
        """Stealth times set for gate choppers ('CODE|mp|Target number': seconds) and the
        level's own time for a gate without one."""
        from . import chopperfix
        native = None if mp else chopperfix.NATIVE_SECONDS.get(code)
        return {'times': dict(self._p.settings.get('stealth_times') or {}),
                'level_default': native or chopperfix.DEFAULT_SECONDS, 'native': bool(native)}

    @safe
    def stealth_set(self, key, seconds=None):
        times = dict(self._p.settings.get('stealth_times') or {})
        if seconds is None:
            times.pop(key, None)
        else:
            times[str(key)] = round(min(3600.0, max(0.5, float(seconds))), 2)
        self._p.set('stealth_times', times)
        return {'ok': True, 'times': times}

    @safe
    def intro_get(self, code, mp=False):
        """The pre-mission camera (introcam.py) as shots."""
        from . import introcam
        path = self._p.level_files(code, mp)['ai']
        r = introcam.read(self._p.read(path))
        if not r:
            return {'shots': [], 'none': True}
        r.update(max_shots=introcam.MAX_SHOTS, modded=self._p.is_modded(path), path=path)
        return r

    @safe
    def intro_set(self, code, mp, shots):
        from . import introcam
        path = self._p.level_files(code, mp)['ai']
        self._p.write(path, introcam.write(self._p.read(path), shots))
        return dict(self.intro_get(code, mp), ok=True, modded_files=self._p.modded_files())

    @safe
    def intro_revert(self, code, mp):
        """The level's own flyover back (the rest of the AI file stays as it is)."""
        from . import introcam
        path = self._p.level_files(code, mp)['ai']
        cur, orig = self._p.read(path), self._p.read(path, original=True)
        rc, ro = introcam.read_blocks(cur), introcam.read_blocks(orig)
        if not rc or not ro:
            return {'error': 'This level has no pre-mission camera'}
        self._p.write(path, bytes(cur[:rc[0]['off']]) + bytes(orig[ro[0]['off']:ro[2]]) + bytes(cur[rc[2]:]))
        return dict(self.intro_get(code, mp), ok=True, modded_files=self._p.modded_files())

    @safe
    def unity_export(self, code, mp, pipeline='URP'):
        """Export to Unity (unityexport.py): a 'Satcom' folder in a chosen folder."""
        import webview
        from . import unityexport
        r = self._file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return {'cancelled': True}
        return unityexport.export(self, code, bool(mp), r if isinstance(r, str) else r[0], pipeline)

    @safe
    def world_export_obj(self, code, mp):
        import webview
        r = self._file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return {'cancelled': True}
        folder = os.path.join(r if isinstance(r, str) else r[0], f'{code}{"_2P" if mp else ""}_level')
        os.makedirs(folder, exist_ok=True)
        path = self._level_pck(code, mp)
        d, ts = self._archive(path)
        w = world.parse(d)
        names = {}
        for t in ts:
            k = typemodels.base(t.name).lower()
            if k in names:
                continue
            fn = os.path.splitext(k)[0] + '.png'
            texture.to_image(d, t).save(os.path.join(folder, fn))
            names[k] = fn
        obj, mtl = world.to_obj(d, w, f'{code}.mtl', names)
        with open(os.path.join(folder, f'{code}.obj'), 'w') as f:
            f.write(obj)
        with open(os.path.join(folder, f'{code}.mtl'), 'w') as f:
            f.write(mtl)
        return {'saved': folder, 'meshes': len(w.meshes)}

    @safe
    def collision_export(self, code, mp):
        """The level's collision as <code>_collision.obj/.mtl in a chosen folder."""
        import webview
        from . import collisionmesh
        r = self._file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return {'cancelled': True}
        folder = r if isinstance(r, str) else r[0]
        obj, mtl, counts = collisionmesh.export(self._p.read(self._level_pck(code, mp)))
        name = f'{code}{"_2P" if mp else ""}_collision'
        with open(os.path.join(folder, name + '.obj'), 'w') as f:
            f.write(obj.replace('mtllib collision.mtl', f'mtllib {name}.mtl'))
        with open(os.path.join(folder, name + '.mtl'), 'w') as f:
            f.write(mtl)
        return {'saved': os.path.join(folder, name + '.obj'), 'triangles': sum(counts.values()),
                'surfaces': {str(k): v for k, v in counts.items()}}

    @safe
    def collision_pick(self, code, mp):
        """Choose a collision .obj; says whether the level has collision to overwrite."""
        import webview
        from . import collisionmesh
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Wavefront OBJ (*.obj)',))
        if not r:
            return {'cancelled': True}
        return {'path': r if isinstance(r, str) else r[0],
                'has_collision': collisionmesh.has_collision(self._p.read(self._level_pck(code, mp)))}

    @safe
    def collision_import(self, code, mp, path, replace, up='y', scale=1.0):
        """Add the .obj as invisible collision; replace = the level's own surfaces become
        drive-through first, so only the imported mesh is solid."""
        from . import collisionmesh
        lp = self._level_pck(code, mp)
        old = self._p.read(lp)
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
        refs = [self._p.read(self._level_pck(c, False)) for c in ('PG1', 'FR1', 'GE1')]
        nd, rep = collisionmesh.import_mesh(old, text, refs, up='z' if up == 'z' else 'y',
                                            replace=bool(replace), scale=float(scale or 1.0))
        self._store_archive(lp, nd)
        if hasattr(self, '_edits'):
            self._edits.pop(lp.upper(), None)
        rep['surfaces'] = {str(k): v for k, v in rep['surfaces'].items()}
        rep['size_mb'] = round(len(nd) / 1048576, 1)
        rep['grew_mb'] = round((len(nd) - len(old)) / 1048576, 1)
        res = {'ok': True, 'report': rep, 'modded': self._p.modded_files()}
        if rep['grew_mb'] > 2:
            res['warning'] = (f'The level grew by {rep["grew_mb"]} MB ({rep["size_mb"]} MB now). The PS2 has little memory: '
                              'use a simpler collision mesh (a few thousand triangles) if the level does not load.')
        warn = self._pg_drop_warning(code, nd)
        if warn:
            res['warning'] = (res.get('warning', '') + ' ' + warn).strip()
        return res

    @safe
    def world_import_obj(self, code, mp):
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Wavefront OBJ (*.obj)',))
        if not r:
            return {'cancelled': True}
        fn = r if isinstance(r, str) else r[0]
        path = self._level_pck(code, mp)
        d, ts = self._archive(path)
        w = world.parse(d)
        with open(fn, encoding='latin1') as f:
            nd, changed, skipped = world.from_obj(d, w, f.read())
        if changed:
            # rebuild collision for the moved geometry
            e = leveledit.LevelEdit(nd)
            for gi in range(len(e.track.groups)):
                e.track.mark(gi)
            e.ti = leveledit.normalize(e.pieces, e.track)
            p = e.pieces[e.ti]
            p.body = p.body[:p.data_off] + e.track.serialize()
            from . import vkstream
            nd = vkstream.join(e.pieces, e.tail_path)
            self._store_archive(path, nd)
        return {'changed': changed, 'skipped': skipped[:20], 'nskipped': len(skipped)}

    @safe
    def pick_blend(self):
        """Choose the .blend whose packed textures a model uses."""
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Blender file (*.blend)',))
        if not r:
            return {'cancelled': True}
        return {'path': r if isinstance(r, str) else r[0]}

    @safe
    def level_new_obj(self, code, mp, opts):
        """New level from an .obj: pick the file, then build_level_obj."""
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Wavefront OBJ (*.obj)',))
        if not r:
            return {'cancelled': True}
        return self.build_level_obj(code, mp, r if isinstance(r, str) else r[0], opts)

    REMOVE_KINDS = {'AI', 'Target', 'Weapon', 'Plane', 'Pfx', 'Sound', 'Splash'}

    def build_level_obj(self, code, mp, obj_path, opts=None):
        """The level slot's road and scenery replaced by the model (objlevel.build), with
        auto collision; optionally the slot's props and water removed and its enemies,
        targets, pickups and effects cleared. The start (and the weapons van) move onto
        the model."""
        from . import objlevel
        o = dict(opts or {})
        obj_text, mtl_text, images, missing = objlevel.read_files(obj_path)
        # textures packed in a .blend (the .mtl then names files that do not exist): Blender
        # saves each material's image out of it
        mats = set(re.findall(r'^usemtl (.+?)\s*$', obj_text, re.M))
        # first straight out of the .blend (no Blender needed): the one chosen, the one the
        # .mtl names, or any beside the .obj
        blend_direct = None
        if missing and o.get('blend') is not False:
            from PIL import Image
            from . import blendfile
            cands = ([o['blend']] if o.get('blend') else []) + blendfile.find_blends(obj_path, mtl_text)
            for bp in dict.fromkeys(cands):
                try:
                    packed = blendfile.packed_images(bp)
                except Exception:      # noqa: BLE001  (not a .blend we can read: Blender may)
                    continue
                got = 0
                for nm in list(missing):
                    data = packed.get(nm.lower())
                    if data is None:
                        continue
                    try:
                        images[nm.lower()] = Image.open(io.BytesIO(data)).convert('RGBA')
                    except Exception:      # noqa: BLE001
                        continue
                    missing.remove(nm)
                    got += 1
                if got:
                    blend_direct = (os.path.basename(bp), got)
                if not missing:
                    break
        blend = o.get('blend') or None
        if not missing:
            blend = None                                       # nothing left for Blender to do
        elif not blend and o.get('blend') is not False:          # False = do not look for one
            blend = objlevel.blend_of(obj_path, mtl_text)
        mat_images, blend_note = None, None
        if blend:
            blender = objlevel.find_blender(self._p.settings.get('blender'))
            if not blender:
                blend_note = (f'The textures are packed in {os.path.basename(blend)}, but Blender was not found '
                              'to read them. Install Blender, or save the images next to the .obj.')
            else:
                out = os.path.join(os.path.dirname(os.path.abspath(obj_path)),
                                   os.path.splitext(os.path.basename(obj_path))[0] + '_textures')
                mat_images = objlevel.blend_textures(blender, blend, mats, out)
        path = self._level_pck(code, mp)
        refs = [self._p.read(self._level_pck(c, False)) for c in ('PG1', 'FR1', 'GE1')]
        # texture names the props archive and the program use: everything else the old
        # scenery used is removed to make room for the model's textures
        dname = f'{"MP" if mp else ""}{code}D.PCK'
        keep = objlevel.names_in(self._p.read(ELF))
        if dname in self._p.list_dir(code):
            keep |= objlevel.names_in(self._p.read(f'{code}/{dname}'))
        nd, rep = objlevel.build(self._p.read(path), obj_text, mtl_text, images,
                                 up='z' if o.get('up') == 'z' else 'y', scale=float(o.get('scale') or 1.0),
                                 auto_collision=bool(o.get('auto_collision', True)), mat_images=mat_images,
                                 step_slopes=bool(o.get('step_slopes')), step_height=float(o.get('step_height') or 1.5),
                                 ref_archives=refs, keep_names=keep, max_tex=int(o.get('max_tex') or objlevel.MAX_TEX),
                                 sun=self._level_sun(code, mp) if o.get('sun_light', True) else None)
        if blend and mat_images is not None:
            rep['blend'] = os.path.basename(blend)
            rep['blend_textures'] = len({fn for fn, _im in mat_images.values()})
        if blend_direct and 'blend' not in rep:
            rep['blend'], rep['blend_textures'] = blend_direct
        if blend_note:
            rep['blend_note'] = blend_note
        if missing and not rep.get('missing_textures'):
            rep['missing_textures'] = list(missing)
        if rep.get('missing_textures'):
            rep['texture_hint'] = ('These images are not beside the model. If they are packed in the .blend, put the '
                                   '.blend next to the .obj (or pick it under "Textures packed in a .blend"); otherwise '
                                   'copy the image files next to the .obj.')
        done = [path]
        if o.get('remove_water', True):
            nd, rep['water_bodies'] = objlevel.clear_water(nd)
            wtr = next((n for n in self._p.list_dir(code) if n.upper() == f'{code}.WTR'), None)
            if wtr:
                wd, _n = objlevel.clear_water(self._p.read(f'{code}/{wtr}'))
                self._p.write(f'{code}/{wtr}', wd)
                done.append(f'{code}/{wtr}')
        self._store_archive(path, nd)
        if hasattr(self, '_edits'):
            self._edits.pop(path.upper(), None)
        if o.get('remove_props', True):
            dname = f'{"MP" if mp else ""}{code}D.PCK'
            if dname in self._p.list_dir(code):
                dd, rep['props_removed'] = objlevel.hide_props(self._p.read(f'{code}/{dname}'))
                self._store_archive(f'{code}/{dname}', dd)
                done.append(f'{code}/{dname}')
        files = self._p.level_files(code, mp)
        if o.get('keep_objects'):
            files = dict(files, objects=None)          # spawns, start and van stay where they are
        else:
            sx, sy, sz = objlevel.spawn_point(nd)
            rep['start'] = [round(sx, 2), round(sy, 2), round(sz, 2)]
        if files['objects']:
            of = objtxt.parse(self._p.read_text(files['objects']))
            keep, removed = [], 0
            for b in of.blocks:
                van = b.kind == 'AI' and b.get('Type') in ('Weapons_Van', 'Weapons_Boat')
                if b.kind == 'StartPos':
                    b.set('XYZ', f'{sx:.6f} {sy:.6f} {sz:.6f}')
                elif van:
                    b.set('XYZ', f'{sx:.6f} {sy + 40:.6f} {sz:.6f}')
                    b.fields = [f for f in b.fields if f[0] != 'TrigXYZ'] + [['TrigXYZ', f'{sx:.6f} {sy:.6f} {sz + 4:.6f}']]
                elif o.get('clear_objects', True) and b.kind in self.REMOVE_KINDS:
                    removed += 1
                    continue
                keep.append(b)
            of.blocks = keep
            self._p.write(files['objects'], objtxt.write(of))
            done.append(files['objects'])
            rep['objects_removed'] = removed
        # a separate collision mesh: the model's own triangles are left out of collision and
        # the collision .obj (same up axis and scale) is the only solid surface
        coll = o.get('collision_obj') or None
        if coll:
            cr = self.collision_import(code, mp, coll, True, 'z' if o.get('up') == 'z' else 'y', float(o.get('scale') or 1.0))
            if isinstance(cr, dict) and cr.get('error'):
                return cr
            rep['collision_mesh'] = {'file': os.path.basename(coll), 'triangles': cr['report'].get('triangles')}
            nd = self._p.read(path)
        # remembered for Reimport (the same files and settings, nothing else moved)
        ims = dict(self._p.settings.get('obj_imports') or {})
        ims[f'{"MP" if mp else ""}{code}'] = {'obj': os.path.abspath(obj_path), 'collision': coll,
                                              'opts': {k: v for k, v in o.items() if k not in ('collision_obj', 'keep_objects')}}
        self._p.set('obj_imports', ims)
        self._cat = {}
        self._lib = None
        res = {'ok': True, 'report': rep, 'files': done, 'modded': self._p.modded_files()}
        warn = self._pg_drop_warning(code, nd)
        if warn:
            res['warning'] = warn
        return res

    @safe
    def obj_import_info(self, code, mp=False):
        """The model last imported into this level slot (for Reimport), or None."""
        r = (self._p.settings.get('obj_imports') or {}).get(f'{"MP" if mp else ""}{code}')
        if r:
            r = dict(r, exists=os.path.isfile(r['obj']),
                     collision_exists=bool(r.get('collision')) and os.path.isfile(r['collision']))
        return {'last': r}

    @safe
    def level_reimport_obj(self, code, mp):
        """Build the level again from the model last imported (after editing it): the same
        files and settings; spawns, start, water and props stay as they are now."""
        last = (self._p.settings.get('obj_imports') or {}).get(f'{"MP" if mp else ""}{code}')
        if not last:
            return {'error': 'No model has been imported into this level yet'}
        if not os.path.isfile(last['obj']):
            return {'error': f'{last["obj"]} is not there any more'}
        o = dict(last.get('opts') or {}, keep_objects=True, remove_props=False, remove_water=False,
                 collision_obj=last.get('collision') if last.get('collision') and os.path.isfile(last['collision']) else None)
        return self.build_level_obj(code, mp, last['obj'], o)

    @safe
    def pick_obj(self):
        """Choose an .obj (e.g. a collision mesh for a new level)."""
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Wavefront OBJ (*.obj)',))
        if not r:
            return {'cancelled': True}
        return {'path': r if isinstance(r, str) else r[0]}

    @safe
    def tex_archives(self):
        out = []
        for a in self._p.texture_archives():
            out.append({'path': a, 'modded': self._p.is_modded(a)})
        return out

    ALL = 'ALL'      # the textures page's "All archives" pseudo-archive

    def _tex_ref(self, path, i):
        """(archive, index) of item i of path; for ALL, from the list tex_list built."""
        if path == self.ALL:
            if not getattr(self, '_tex_all', None):
                self.tex_list(self.ALL)
            return self._tex_all[int(i)]
        return path, int(i)

    @safe
    def tex_list(self, path):
        def item(i, t, arc=None):
            it = {'i': i, 'name': t.name.replace('\\', '/').split('/')[-1], 'full': t.name,
                  'w': t.w, 'h': t.h, 'fmt': texture.PSM_NAMES.get(t.psm, hex(t.psm)), 'mips': t.nlevels}
            if arc:
                it['arc'] = arc
            return it
        if path == self.ALL:
            items, refs = [], []
            for arc in self._p.texture_archives():
                _d, ts = self._archive(arc)
                for k, t in enumerate(ts):
                    items.append(item(len(refs), t, arc))
                    refs.append((arc, k))
            self._tex_all = refs
            return {'path': path, 'modded': False, 'items': items}
        d, ts = self._archive(path)
        return {'path': path, 'modded': self._p.is_modded(path),
                'items': [item(i, t) for i, t in enumerate(ts)]}

    def _png(self, img, max_side=None):
        if max_side:
            img = img.copy()
            img.thumbnail((max_side, max_side))
        bio = io.BytesIO()
        img.save(bio, 'PNG')
        return 'data:image/png;base64,' + base64.b64encode(bio.getvalue()).decode()

    @safe
    def tex_thumbs(self, path, start, count, size=96):
        if path == self.ALL and not getattr(self, '_tex_all', None):
            self.tex_list(self.ALL)
        n = len(self._tex_all) if path == self.ALL else len(self._archive(path)[1])
        out = []
        for i in range(start, min(n, start + count)):
            arc, k = self._tex_ref(path, i)
            d, ts = self._archive(arc)
            out.append(self._png(texture.to_image(d, ts[k]), size))
        return {'start': start, 'images': out}

    @safe
    def tex_image(self, path, i):
        path, i = self._tex_ref(path, i)
        d, ts = self._archive(path)
        return {'png': self._png(texture.to_image(d, ts[i]))}

    @safe
    def tex_export(self, path, i):
        import webview
        path, i = self._tex_ref(path, i)
        d, ts = self._archive(path)
        t = ts[i]
        name = os.path.splitext(t.name.replace('\\', '/').split('/')[-1])[0] + '.png'
        r = self._file_dialog(webview.FileDialog.SAVE, save_filename=name, file_types=('PNG image (*.png)',))
        if not r:
            return {'cancelled': True}
        out = r if isinstance(r, str) else r[0]
        texture.to_image(d, t).save(out)
        return {'saved': out}

    @safe
    def tex_export_all(self, path):
        import webview
        r = self._file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return {'cancelled': True}
        folder = r if isinstance(r, str) else r[0]
        if path == self.ALL:            # every archive, one subfolder each
            total = 0
            for arc in self._p.texture_archives():
                total += self._export_textures(arc, folder)
            return {'saved': folder, 'count': total}
        n = self._export_textures(path, folder)
        return {'saved': os.path.join(folder, path.replace('/', '_')), 'count': n}

    def _export_textures(self, path, folder):
        d, ts = self._archive(path)
        sub = os.path.join(folder, path.replace('/', '_'))
        os.makedirs(sub, exist_ok=True)
        used = set()
        for t in ts:
            base = os.path.splitext(t.name.replace('\\', '/').split('/')[-1])[0]
            n, k = base, 2
            while n.lower() in used:
                n = f'{base}_{k}'; k += 1
            used.add(n.lower())
            texture.to_image(d, t).save(os.path.join(sub, n + '.png'))
        return len(ts)

    def _import_into(self, path, pairs):
        d, ts = self._archive(path)
        from PIL import Image
        patches = []
        for i, file in pairs:
            with Image.open(file) as im:
                patches += texture.encode(d, ts[i], im)
        nd = texture.apply_patches(d, patches)
        self._p.write(path, nd)
        self._arc.pop(path.upper(), None)

    @safe
    @safe
    def tex_copies(self, path, i):
        """Every texture in the game with this one's file name: [{arc, i, w, h}] (the
        Interceptor's interceptor_all.rgb is in MENU.PCK and in each level's story and
        2-player archive; a level's sky textures in both of its archives - the game draws
        the copy of the archive it has loaded, so replacing one copy changes only that)."""
        arc0, k0 = self._tex_ref(path, i)
        d0, ts0 = self._archive(arc0)
        key = ts0[k0].name.replace('\\', '/').split('/')[-1].lower()
        out = []
        for arc in self._p.texture_archives():
            try:
                d, ts = self._archive(arc)
            except Exception:      # noqa: BLE001
                continue
            for j, t in enumerate(ts):
                if t.name.replace('\\', '/').split('/')[-1].lower() == key:
                    out.append({'arc': arc, 'i': j, 'w': t.w, 'h': t.h, 'this': arc == arc0 and j == k0})
        return {'name': key, 'copies': out}

    @safe
    def tex_import(self, path, i, everywhere=False):
        """Replace a texture from an image; everywhere = every copy with the same file name
        in every archive (each in its own size and format)."""
        import webview
        r = self._file_dialog(webview.FileDialog.OPEN, file_types=('Images (*.png;*.jpg;*.jpeg;*.bmp;*.tga)',))
        if not r:
            return {'cancelled': True}
        f = r if isinstance(r, str) else r[0]
        arc, k = self._tex_ref(path, i)
        done = [arc]
        if everywhere:
            by_arc = {}
            for c in self.tex_copies(path, i)['copies']:
                by_arc.setdefault(c['arc'], []).append(c['i'])
            for a, idx in by_arc.items():
                self._import_into(a, [(j, f) for j in idx])
            done = sorted(by_arc)
        else:
            self._import_into(arc, [(k, f)])
        return {'ok': True, 'png': self.tex_image(arc, k)['png'], 'archives': done, 'modded': self._p.modded_files()}

    @safe
    def tex_import_folder(self, path):
        """Import every PNG in a folder whose name matches a texture in the archive
        (the names tex_export_all writes)."""
        import webview
        r = self._file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return {'cancelled': True}
        folder = r if isinstance(r, str) else r[0]
        if path == self.ALL:            # the layout tex_export_all(ALL) writes: one subfolder per archive
            count = 0
            for arc in self._p.texture_archives():
                sub = os.path.join(folder, arc.replace('/', '_'))
                if os.path.isdir(sub):
                    count += self._import_folder(arc, sub)
            if not count:
                return {'error': 'No archive subfolders with matching PNGs (use the layout Export all writes).'}
            return {'ok': True, 'count': count}
        n = self._import_folder(path, folder)
        if not n:
            return {'error': 'No PNGs in that folder match texture names in this archive.'}
        return {'ok': True, 'count': n}

    def _import_folder(self, path, folder):
        d, ts = self._archive(path)
        names = {}
        used = set()
        for i, t in enumerate(ts):
            base = os.path.splitext(t.name.replace('\\', '/').split('/')[-1])[0]
            n, k = base, 2
            while n.lower() in used:
                n = f'{base}_{k}'; k += 1
            used.add(n.lower())
            names[n.lower()] = i
        pairs = []
        for fn in os.listdir(folder):
            b, ext = os.path.splitext(fn)
            if ext.lower() == '.png' and b.lower() in names:
                pairs.append((names[b.lower()], os.path.join(folder, fn)))
        if pairs:
            self._import_into(path, pairs)
        return len(pairs)

    # ------------------------------------------------------------ build / play
    @safe
    def build_start(self):
        if self._job['running']:
            return {'error': 'A build is already running'}
        self._job = {'running': True, 'log': ['Starting build...'], 'done': False, 'error': None, 'out': None}

        def run():
            try:
                for code in pgcode.LEVEL_CLASS:          # a level that would quit at load
                    for mp in (False, True):
                        lp = self._level_pck(code, mp)
                        if self._p.is_modded(lp):
                            w = self._pg_drop_warning(code, self._p.read(lp))
                            if w:
                                self._job['log'].append('WARNING: ' + w)
                if self._sync_mission_sky():
                    self._job['log'].append("15th mission: its sky follows Key West 1's")
                out, rep = self._p.build(progress=lambda m: self._job['log'].append(m))
                self._job['log'] += rep or ['No modded files - the output is a copy of the original.']
                self._job['log'].append(f'Done: {out}')
                self._job['out'] = out
            except Exception as e:
                traceback.print_exc()
                self._job['error'] = str(e)
                self._job['log'].append('Build failed: ' + str(e))
            finally:
                self._job['running'] = False
                self._job['done'] = True
        threading.Thread(target=run, daemon=True).start()
        return self._job

    @safe
    def build_status(self):
        return self._job

    @safe
    def play(self, which='modded'):
        exe = self._p.settings.get('pcsx2')
        if not exe or not os.path.exists(exe):
            return {'error': 'Set the PCSX2 program on the Home page first.'}
        iso = self._p.settings['out_iso'] if which == 'modded' else self._p.settings['iso']
        if not os.path.isfile(iso):
            return {'error': 'Build the modded ISO first.' if which == 'modded' else 'Original ISO not found.'}
        import re as _re
        from . import dialogs
        flat = _re.search(r'/flatpak/(?:app|exports/bin)/([A-Za-z0-9_.\-]+)', exe.replace('\\', '/'))
        if flat and not os.name == 'nt':
            # a Flatpak program cannot be started by its path inside the Flatpak tree: run it
            # through flatpak, giving it the folder the disc image is in
            import shutil as _sh
            if not _sh.which('flatpak'):
                return {'error': 'This PCSX2 is a Flatpak, but the flatpak command was not found.'}
            subprocess.Popen(['flatpak', 'run', f'--filesystem={os.path.dirname(os.path.abspath(iso))}',
                              flat.group(1), iso], env=dialogs.host_env())
        elif exe.lower().endswith('.app') and os.path.isdir(exe):          # macOS app bundle
            subprocess.Popen(['open', '-a', exe, '--args', iso], env=dialogs.host_env())
        else:
            if not os.name == 'nt' and not os.access(exe, os.X_OK):      # e.g. a downloaded AppImage
                return {'error': f'PCSX2 is not executable: chmod +x "{exe}"'}
            subprocess.Popen([exe, iso], cwd=os.path.dirname(exe), env=dialogs.host_env())
        return {'ok': True, 'iso': iso}

    @safe
    def open_folder(self, which):
        p = self._p.root if which == 'workspace' else os.path.dirname(self._p.settings['out_iso'])
        from . import dialogs
        dialogs.open_path(p)
        return {'ok': True}
