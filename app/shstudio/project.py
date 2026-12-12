"""Workspace: settings, the original disc, and the modded-file overlay.

Modded files live in <workspace>/mods/<DISC PATH> (e.g. mods/FR1/OBJECTS.TXT).
Reading a file returns the modded copy when there is one, else the disc's.
The original ISO is never written to.
"""
import json
import os
import re
import threading

from . import iso as isomod

LEVELS = [  # (folder, display name) in the order the game's level table lists them
    ('PG1', 'Proving Grounds 1'), ('GE1', 'Germany 1'), ('VE1', 'Venice 1'),
    ('KW1', 'Key West 1'), ('FR1', 'France 1'), ('PAN1', 'Panama 1'),
    ('PG2', 'Proving Grounds 2'), ('EN2', 'England'), ('GE2', 'Germany 2'),
    ('PAN2', 'Panama 2'), ('FR2', 'France 2'), ('KW2', 'Key West 2'),
    ('VE2', 'Venice 2'), ('MID', 'Mideast'),
]

# The 15th mission (newslot.py): the game's unused level 0, files in a folder TEST the
# Studio adds to the disc. Until the mission's own copy of a file is saved, it reads Key
# West 1's (the mission is built on the Key West level class and starts as its copy).
MISSION, MISSION_BASE = 'TEST', 'KW1'
MISSION_FILES = {  # file in TEST -> Key West 1's
    'TEST.PCK': 'KW1.PCK', 'TESTD.PCK': 'KW1D.PCK', 'MPTEST.PCK': 'MPKW1.PCK', 'MPTESTD.PCK': 'MPKW1D.PCK',
    'TEST.AI': 'KW1.AI', 'TEST.WTR': 'KW1.WTR', 'OBJECTS.TXT': 'OBJECTS.TXT', 'NPC.TXT': 'NPC.TXT',
    'PFX.TXT': 'PFX.TXT', 'MPOBJS.TXT': 'MPOBJS.TXT', 'MPNPC.TXT': 'MPNPC.TXT', 'MPPFX.TXT': 'MPPFX.TXT',
}
MISSION_NAME = 'New mission (15th)'
# More custom levels share the slot (newslot.py: L1/R1 on card 15 picks one). Each lives in
# its own folder whose four letters are also its file stem: TEST (TEST.PCK...), T001
# (T001.PCK, MPT001.PCK, T001.AI...), T002... Their list is the settings' 'custom_levels'.


def custom_folder_ok(code):
    return code == MISSION or (len(code) == 4 and code[0] == 'T' and code[1:].isdigit())

DEFAULT_ISO = os.path.join(os.path.expanduser('~'), 'Desktop', 'Games', 'PCSX2', 'Games', 'SpyHunter (USA).iso')
DEFAULT_PCSX2 = os.path.join(os.path.expanduser('~'), 'Desktop', 'Games', 'PCSX2', 'pcsx2-qt.exe')


class Project:
    def __init__(self, root):
        self.root = root
        self.mods = os.path.join(root, 'mods')
        self.settings_path = os.path.join(root, 'settings.json')
        os.makedirs(self.mods, exist_ok=True)
        self.lock = threading.RLock()
        self.settings = {'iso': '', 'pcsx2': '', 'out_iso': ''}
        if os.path.isfile(self.settings_path):
            try:
                with open(self.settings_path, encoding='utf-8') as f:
                    self.settings.update(json.load(f))
            except (OSError, ValueError):
                pass
        if not self.settings['iso'] and os.path.isfile(DEFAULT_ISO):
            self.settings['iso'] = DEFAULT_ISO
        if not self.settings['pcsx2'] and os.path.isfile(DEFAULT_PCSX2):
            self.settings['pcsx2'] = DEFAULT_PCSX2
        if not self.settings['out_iso']:
            self.settings['out_iso'] = os.path.join(root, 'SpyHunter (USA) [Modded].iso')
        self._iso = None
        self._iso_path = None
        self.save_settings()

    # ------------------------------------------------------------ settings
    def save_settings(self):
        with open(self.settings_path, 'w', encoding='utf-8') as f:
            json.dump(self.settings, f, indent=2)

    def set(self, key, value):
        self.settings[key] = value
        if key == 'iso':
            self._iso = None
        self.save_settings()

    # ------------------------------------------------------------ disc access
    def iso(self):
        with self.lock:
            p = self.settings.get('iso')
            if not p or not os.path.isfile(p):
                raise FileNotFoundError('Choose your Spy Hunter (USA) ISO on the Home page first.')
            if self._iso is None or self._iso_path != p:
                if self._iso:
                    self._iso.close()
                self._iso = isomod.Iso(p)
                self._iso_path = p
                if not self._iso.get('SLUS_200.56'):
                    raise ValueError('That ISO is not Spy Hunter (USA) - SLUS_200.56 is missing.')
            return self._iso

    def mod_path(self, disc_path):
        return os.path.join(self.mods, *disc_path.replace('\\', '/').upper().split('/'))

    def is_modded(self, disc_path):
        return os.path.isfile(self.mod_path(disc_path))

    def custom_levels(self):
        """The custom levels in card order: [{'folder', 'name', 'title', texts...}]. An
        older workspace's single 15th mission ('mission15') becomes the first."""
        cl = self.settings.get('custom_levels')
        if cl is None:
            m = dict(self.settings.get('mission15') or {})
            cl = []
            if m.pop('enabled', False):
                cl = [dict(m, folder=MISSION)]
            self.settings['custom_levels'] = cl
        return [dict(x) for x in cl if custom_folder_ok(x.get('folder', ''))]

    def set_custom_levels(self, cl):
        self.set('custom_levels', [dict(x) for x in cl])
        self.settings.pop('mission15', None)
        self.save_settings()

    def custom_codes(self):
        return [x['folder'] for x in self.custom_levels()]

    def is_custom(self, code):
        return code.upper() in self.custom_codes()

    def mission_on(self):
        return bool(self.custom_levels())

    def custom_file_names(self, code):
        """The files a custom level always has (the TEST names with its own stem)."""
        return [n.replace(MISSION, code) for n in MISSION_FILES]

    def _mission_base(self, disc_path):
        """Key West 1's file a custom level's file starts from (None when it is not one)."""
        folder, _, name = disc_path.replace('\\', '/').upper().rpartition('/')
        if custom_folder_ok(folder):
            name = name.replace(folder, MISSION) if folder != MISSION else name
            if name in MISSION_FILES:
                return f'{MISSION_BASE}/{MISSION_FILES[name]}'
        return None

    def read(self, disc_path, original=False):
        mp = self.mod_path(disc_path)
        if not original and os.path.isfile(mp):
            with open(mp, 'rb') as f:
                return f.read()
        base = self._mission_base(disc_path)
        if base:
            disc_path = base
        with self.lock:
            return self.iso().read_file(disc_path)

    def read_text(self, disc_path, original=False):
        return self.read(disc_path, original).decode('latin1')

    def write(self, disc_path, data):
        """Store a modded file; storing bytes equal to the original removes the mod."""
        mp = self.mod_path(disc_path)
        if isinstance(data, str):
            data = data.encode('latin1')
        try:
            orig = self.read(disc_path, original=True)
        except FileNotFoundError:          # a file the disc does not have (added at build)
            orig = None
        if data == orig:
            if os.path.isfile(mp):
                os.remove(mp)
            return False
        os.makedirs(os.path.dirname(mp), exist_ok=True)
        tmp = mp + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, mp)
        return True

    def revert(self, disc_path):
        mp = self.mod_path(disc_path)
        if os.path.isfile(mp):
            os.remove(mp)

    # ------------------------------------------------------------ audio overlay
    # Replaced sounds are kept one file per sound in mods/_audio/<name in the MPK>
    # and packed into DATA/AUDIO.MPK at build time (the archive is 145 MB).
    AUDIO_PATH = 'DATA/AUDIO.MPK'

    def audio_dir(self):
        return os.path.join(self.mods, '_audio')

    def audio_mod_path(self, name):
        return os.path.join(self.audio_dir(), *name.lstrip('.#').split('/'))

    def audio_mods(self):
        out = {}
        root = self.audio_dir()
        for dp, dn, fn in os.walk(root):
            for n in fn:
                if n.endswith('.tmp'):
                    continue
                full = os.path.join(dp, n)
                out[os.path.relpath(full, root).replace(chr(92), '/')] = full
        return out

    def modded_files(self):
        out = []
        for dp, dn, fn in os.walk(self.mods):
            dn[:] = [x for x in dn if not x.startswith('_')]
            for n in fn:
                if n.endswith('.tmp'):
                    continue
                full = os.path.join(dp, n)
                rel = os.path.relpath(full, self.mods).replace('\\', '/')
                out.append(rel)
        return sorted(out)

    def list_dir(self, folder):
        pre = folder.upper().rstrip('/') + '/'
        if custom_folder_ok(pre[:-1]):
            code = pre[:-1]
            names = set(self.custom_file_names(code)) if self.is_custom(code) else set()
            mdir = os.path.join(self.mods, code)
            if os.path.isdir(mdir):
                names |= {n for n in os.listdir(mdir) if os.path.isfile(os.path.join(mdir, n)) and not n.endswith('.tmp')}
            return sorted(names)
        names = {e.name for e in self.iso().files() if e.path.upper().startswith(pre)
                 and '/' not in e.path[len(pre):]}
        # files the Studio adds to the disc (e.g. a Proving Grounds traffic list)
        mdir = os.path.join(self.mods, folder.rstrip('/'))
        if os.path.isdir(mdir):
            names |= {n for n in os.listdir(mdir) if os.path.isfile(os.path.join(mdir, n)) and not n.endswith('.tmp')}
        return sorted(names)

    def is_added(self, disc_path):
        """A modded file the original disc does not have."""
        return self.iso().get(disc_path) is None

    # ------------------------------------------------------------ levels
    def level_files(self, code, mp=False):
        names = self.list_dir(code)

        def pick(pattern):
            for n in names:
                if re.fullmatch(pattern, n, re.I):
                    return f'{code}/{n}'
            return None
        if mp:
            return {'objects': pick(r'MPOBJS\d?\.TXT'), 'npc': pick(r'MPNPC\d?\.TXT'),
                    'pfx': pick(r'MPPFX\d?\.TXT'), 'ai': pick(re.escape(code) + r'\.AI')}
        return {'objects': pick(r'OBJECTS\d?\.TXT'), 'npc': pick(r'NPC\d?\.TXT'),
                'pfx': pick(r'PFX\d?\.TXT'), 'ai': pick(re.escape(code) + r'\.AI')}

    def texture_archives(self):
        out = []
        for e in self.iso().files():
            if e.path.upper().endswith('.PCK') or e.path.upper().endswith('.JNK'):
                out.append(e.path)
        for code in self.custom_codes():         # the custom levels' archives
            out += [f'{code}/{n}' for n in self.custom_file_names(code) if n.endswith('.PCK')]
        return sorted(out)

    def stealth_table(self):
        """The stealth times set for gate choppers (settings 'stealth_times', keyed
        'CODE|mp|Target number') as (x, y, seconds) of each gate, for chopperfix."""
        from . import objtxt
        out = []
        for key, sec in (self.settings.get('stealth_times') or {}).items():
            try:
                code, mp, idx = key.split('|')
                text = self.read_text(self.level_files(code, mp == '1')['objects'])
            except (ValueError, KeyError, OSError, FileNotFoundError):
                continue
            for b in objtxt.parse(text).blocks:
                if b.kind == 'Target' and str(b.index) == idx and b.get('Type') == 'IES_chopper_gate':
                    p = b.xyz('XYZ')
                    if p:
                        out.append((p[0], p[1], sec))
                    break
        return out

    def build(self, progress=None):
        repl = {}
        customs = self.custom_codes()
        for rel in self.modded_files():
            top = rel.split('/')[0].upper()
            if custom_folder_ok(top) and top not in customs:
                continue                          # a removed custom level stays off the disc
            with open(os.path.join(self.mods, rel), 'rb') as f:
                repl[rel] = f.read()
        if self.mission_on():
            # the 15th mission: its whole folder (the disc has none) and the program patch
            from . import newslot
            for code in customs:
                for name in self.custom_file_names(code):
                    rel = f'{code}/{name}'
                    if rel not in repl:
                        repl[rel] = self.read(rel)
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            repl['SLUS_200.56'] = newslot.patch(elf, self.read('SLUS_200.56', original=True),
                                                variants=self.custom_levels())
            if progress and len(customs) > 1:
                progress(f'Custom levels on card 15 (L1/R1 picks one): {", ".join(customs)}')
            if rel.upper().endswith('.PCK'):
                # level archives must keep the game's material/texture order (see leveledit.normalize)
                from . import leveledit
                fixed = leveledit.normalize_archive(repl[rel])
                if fixed is not repl[rel]:
                    repl[rel] = fixed
                    self.write(rel, fixed)
        obj = {c: r for c, r in (self.settings.get('objectives') or {}).items() if c != MISSION or self.mission_on()}
        if obj:
            # objectives per level (objectives.py), patched into the built disc from the settings
            from . import newslot, objectives
            orig = self.read('SLUS_200.56', original=True)
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            new = objectives.patch(elf, orig, obj, newslot._build(orig, {}, '')[1] if self.mission_on() else None)
            if new is not elf:
                repl['SLUS_200.56'] = new
                if progress:
                    progress(f'Objectives: own lists for {", ".join(sorted(obj))}')
        from . import leveldraw
        ld = leveldraw.normalize(self.settings.get('leveldraw') or {})
        ld_on = bool(ld)
        if ld_on:
            # draw distance and sky turn per level (leveldraw.py), into the built disc only
            from . import debugmod
            orig = self.read('SLUS_200.56', original=True)
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            repl['SLUS_200.56'] = leveldraw.patch(elf, orig, ld,
                                                  debugmod.dd_on_address() if self.settings.get('debug_mod') else None)
            if progress:
                progress(f'Draw distance / sky turn for {", ".join(sorted(ld))}')
        if self.settings.get('ram128'):
            # 128 MB RAM (PCSX2 'Enable 128MB RAM (Dev Console)'): crt0 puts the stack at
            # 0x07FE0000 instead of 0x01FE0000, and the engine's own probe then takes it all
            elf = bytearray(repl.get('SLUS_200.56') or self.read('SLUS_200.56'))
            o = 0x100038 - 0xff000
            if elf[o:o + 4] == bytes.fromhex('fe01053c'):
                elf[o:o + 4] = bytes.fromhex('fe07053c')
                repl['SLUS_200.56'] = bytes(elf)
                if progress:
                    progress('128 MB RAM on: the disc needs PCSX2 with "Enable 128MB RAM (Dev Console)"')
        from . import levelstart
        lt, sw = levelstart.normalize(self.settings.get('level_times'), self.settings.get('start_weapons'))
        if lt or sw:
            # time limits and starting weapons (levelstart.py), into the built disc only
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            repl['SLUS_200.56'] = levelstart.patch(elf, self.read('SLUS_200.56', original=True), lt, sw, self.mission_on())
            if progress:
                progress('Time limits / starting weapons: ' + ', '.join(sorted(set(lt) | set(sw))))
        from . import texture, upgrade
        ut = self.settings.get('upgrade_texts') or {}
        pics = set()
        for c in upgrade.ORDER:
            pth = f'{c}/{c}.PCK'
            dd = repl.get(pth) or self.read(pth)
            if upgrade.PIC_NAME.encode() in dd and upgrade.find_texture(dd, upgrade.PIC_NAME):
                pics.add(c)
        if self.mission_on():
            # custom levels share level 0's picture case: when one has its own picture, the
            # others get the game's (9 mm) under the same name
            cpaths = [f'{c}/{c}.PCK' for c in customs]
            have = [p for p in cpaths if upgrade.PIC_NAME.encode() in (repl.get(p) or b'')]
            if have:
                pics.add('TEST')
                from PIL import Image  # noqa: F401
                for p in cpaths:
                    dd = repl.get(p)
                    if dd and p not in have:
                        t0 = upgrade.find_texture(dd, 'weapon_ammo_9mm.rgba')
                        if t0 is not None:
                            repl[p] = upgrade.set_picture(dd, texture.to_image(dd, t0))
        if ut or pics:
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            repl['SLUS_200.56'] = upgrade.patch(elf, self.read('SLUS_200.56', original=True), ut, pics)
            if progress:
                progress('Upgrade screens: ' + ', '.join(sorted(set(ut) | pics)))
        from . import hud, widescreen
        lay = hud.normalize(self.settings.get('hud') or {})
        aspect = self.settings.get('aspect') if self.settings.get('aspect') in widescreen.ASPECTS else None
        if lay or aspect:
            # HUD layout (hud.py) and the screen shape (widescreen.py), into the built disc only
            orig = self.read('SLUS_200.56', original=True)
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            sq = widescreen.squeeze(aspect)
            ed = hud.normalize_edges(self.settings.get('hud_edges') or {})
            elf = hud.patch(elf, orig, lay, sq, ed)
            repl['SLUS_200.56'] = widescreen.patch(elf, orig, aspect, hud.slots_for(lay, sq, ed))
            if progress and lay:
                progress(f'HUD layout: {", ".join(sorted(lay))} moved')
            if progress and aspect:
                progress(f'Screen shape {aspect}: set PCSX2 Aspect Ratio to Stretch')
        # the IES choppers (turbo gate, no collision) in any level: chopperfix.py, when a
        # level's objects place one
        from . import chopperfix
        texts = []
        for f in self.modded_files():
            if f.upper().split('/')[-1].startswith(('OBJECTS', 'MPOBJS')) and f.upper().endswith('.TXT'):
                try:
                    texts.append(self.read_text(f))
                except (OSError, FileNotFoundError):
                    pass
        st_table = self.stealth_table()
        if chopperfix.needed(texts) or st_table:
            orig = self.read('SLUS_200.56', original=True)
            elf = repl.get('SLUS_200.56') or self.read('SLUS_200.56')
            repl['SLUS_200.56'] = chopperfix.patch(elf, orig, st_table)
            if progress:
                progress('IES choppers: turbo and stealth gates, no collision, in every level'
                         + (f' ({len(st_table)} stealth time(s) set)' if st_table else ''))
        am = self.audio_mods()
        if am:
            from . import audio
            if progress:
                progress(f'Packing {len(am)} replaced sound(s) into AUDIO.MPK...')
            base = repl.get(self.AUDIO_PATH) or self.read(self.AUDIO_PATH, original=True)
            byname = {e.name.lstrip('.#'): e.index for e in audio.parse(base)}
            rp = {}
            for name, full in am.items():
                if name in byname:
                    with open(full, 'rb') as f:
                        rp[byname[name]] = f.read()
            repl[self.AUDIO_PATH] = audio.build(base, rp)
        if self.settings.get('debug_mod'):
            # no-clip / free camera / freeze time / freeze camera on the d-pad, patched into
            # the built disc only (the workspace copy of the program is left as it is)
            from . import debugmod
            elf = repl.get(debugmod.ELF_NAME) or self.read(debugmod.ELF_NAME, original=True)
            repl[debugmod.ELF_NAME] = debugmod.patch(elf, external_dd=ld_on)
            if progress:
                progress('Debug mod on: d-pad Up no-clip, Down free camera, Left freeze time, Right freeze camera, R3 uncapped framerate, L3 double draw distance')
        out = self.settings['out_iso']
        bak = self.backup_output(progress)
        try:
            rep = isomod.build(self.settings['iso'], out, repl, progress)
        except Exception:
            if bak and not os.path.exists(out):          # the build failed: the last disc comes back
                os.replace(bak, out)
            raise
        return out, rep

    BACKUPS_KEPT = 5

    def backups_dir(self):
        return os.path.join(os.path.dirname(os.path.abspath(self.settings['out_iso'])), 'ISO backups')

    def backups(self):
        """The kept earlier builds, newest first: [(path, mtime, size)]."""
        d = self.backups_dir()
        if not os.path.isdir(d):
            return []
        out = []
        for n in os.listdir(d):
            if n.lower().endswith('.iso'):
                f = os.path.join(d, n)
                out.append((f, os.path.getmtime(f), os.path.getsize(f)))
        return sorted(out, key=lambda x: -x[1])

    def backup_output(self, progress=None):
        """Before a build: the current modded ISO is moved (not copied: same drive, instant)
        into 'ISO backups' beside it; only the newest BACKUPS_KEPT are kept."""
        import time
        out = self.settings['out_iso']
        if not out or not os.path.isfile(out):
            return None
        d = self.backups_dir()
        os.makedirs(d, exist_ok=True)
        stem = os.path.splitext(os.path.basename(out))[0]
        stamp = time.strftime('%Y-%m-%d %H-%M-%S', time.localtime(os.path.getmtime(out)))
        dst = os.path.join(d, f'{stem} {stamp}.iso')
        k = 2
        while os.path.exists(dst):
            dst = os.path.join(d, f'{stem} {stamp} ({k}).iso')
            k += 1
        os.replace(out, dst)
        for f, _t, _s in self.backups()[self.BACKUPS_KEPT:]:
            try:
                os.remove(f)
            except OSError:
                pass
        if progress:
            progress(f'The last modded ISO was kept in "ISO backups" ({os.path.basename(dst)})')
        return dst
