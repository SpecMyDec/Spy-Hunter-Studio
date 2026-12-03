"""Mod files (.satmod): the whole mod in one file, to keep, share or switch between.

A .satmod is a zip: satcom_mod.json (format, app version, name, date, the mod's settings)
and mods/<every modded file, the same tree as the workspace's mods folder: level files,
the program, _audio replacements...>. Settings that belong to this computer (the ISO,
PCSX2, the output ISO, tools, the theme) are never written or replaced.
"""
import json
import os
import shutil
import time
import zipfile

FORMAT = 1
EXT = '.satmod'
MACHINE_KEYS = {'iso', 'pcsx2', 'out_iso', 'theme', 'themes_saved', 'ffmpeg', 'blender'}
BACKUPS_KEPT = 5


def _mod_settings(settings):
    return {k: v for k, v in settings.items() if k not in MACHINE_KEYS}


def save(project, path, name='', app_version=''):
    """Write the current mod to path. -> number of files"""
    files = []
    for dp, _dn, fn in os.walk(project.mods):
        for n in fn:
            if n.endswith('.tmp'):
                continue
            full = os.path.join(dp, n)
            files.append((full, 'mods/' + os.path.relpath(full, project.mods).replace('\\', '/')))
    meta = {'format': FORMAT, 'app': 'Satcom', 'app_version': app_version, 'name': name or os.path.splitext(os.path.basename(path))[0],
            'saved': time.strftime('%Y-%m-%d %H:%M:%S'), 'settings': _mod_settings(project.settings),
            'files': [a for _f, a in files]}
    tmp = path + '.part'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr('satcom_mod.json', json.dumps(meta, indent=1))
        for full, arc in files:
            z.write(full, arc)
    os.replace(tmp, path)
    return len(files)


def info(path):
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read('satcom_mod.json'))
    if meta.get('format', 0) > FORMAT:
        raise ValueError('This mod file was made by a newer version of Satcom; update to load it.')
    return meta


def backups_dir(project):
    return os.path.join(project.root, 'Mod backups')


def load(project, path, app_version=''):
    """Replace the current mod with the one in path. The current mod is first saved to
    'Mod backups' in the workspace (newest BACKUPS_KEPT kept). -> (meta, backup path or None)"""
    meta = info(path)
    bak = None
    if any(os.scandir(project.mods)) or _mod_settings(project.settings):
        d = backups_dir(project)
        os.makedirs(d, exist_ok=True)
        bak = os.path.join(d, time.strftime('Before loading %Y-%m-%d %H-%M-%S') + EXT)
        save(project, bak, 'Backup before loading ' + meta.get('name', ''), app_version)
        olds = sorted((os.path.join(d, n) for n in os.listdir(d) if n.endswith(EXT)), key=os.path.getmtime, reverse=True)
        for f in olds[BACKUPS_KEPT:]:
            try:
                os.remove(f)
            except OSError:
                pass
    root = os.path.realpath(project.mods)
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.startswith('mods/') and not n.endswith('/')]
        for n in names:                      # nothing may land outside the mods folder
            dst = os.path.realpath(os.path.join(root, n[5:]))
            if not dst.startswith(root + os.sep):
                raise ValueError(f'Unsafe path in the mod file: {n}')
        with project.lock:
            shutil.rmtree(project.mods)
            os.makedirs(project.mods)
            for n in names:
                dst = os.path.join(root, n[5:])
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(n) as src, open(dst, 'wb') as out:
                    shutil.copyfileobj(src, out)
            keep = {k: v for k, v in project.settings.items() if k in MACHINE_KEYS}
            project.settings = dict(keep, **{k: v for k, v in (meta.get('settings') or {}).items() if k not in MACHINE_KEYS})
            project.save_settings()
    return meta, bak
