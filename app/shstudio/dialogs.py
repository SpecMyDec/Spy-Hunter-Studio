"""File dialogs and desktop helpers that work on Windows, Linux and macOS.

pywebview's dialogs take filters like 'Disc image (*.iso)'. On Linux (GTK and Qt) a
pattern is matched exactly as written, so '*.iso' hides 'GAME.ISO', and a Windows-style
'*.exe' filter hides every Linux program (PCSX2 there is an AppImage or a binary with no
extension). So off Windows each '*.ext' pattern also gets its upper-case form and an
'All files (*)' filter is always offered. If pywebview cannot show a dialog (missing or
broken GUI backend), the desktop's own picker is used instead: zenity, then kdialog.
"""
import os
import re
import shutil
import subprocess
import sys

WINDOWS = sys.platform.startswith('win')
MAC = sys.platform == 'darwin'
ALL_FILES = 'All files (*)'


def _both_cases(ft):
    m = re.match(r'^(.*?)\((.*)\)$', ft)
    if not m:
        return ft
    desc, pats = m.group(1), m.group(2).split(';')
    out = []
    for p in pats:
        for q in (p, p[:2] + p[2:].upper() if p.startswith('*.') else p):
            if q not in out:
                out.append(q)
    return f"{desc}({';'.join(out)})"


def program_filters():
    """Filters for picking the PCSX2 program."""
    if WINDOWS:
        return ('Programs (*.exe)',)
    if MAC:
        return (ALL_FILES, 'Applications (*.app)')
    return (ALL_FILES, 'AppImage (*.AppImage;*.appimage)')


def file_dialog(win, kind, save_filename='', file_types=()):
    """Like pywebview's create_file_dialog (kind = OPEN_DIALOG / SAVE_DIALOG /
    FOLDER_DIALOG). Returns a tuple of paths, or None when cancelled."""
    import webview
    folder = kind == webview.FileDialog.FOLDER
    ft = tuple(file_types or ())
    if not WINDOWS and not folder:
        ft = tuple(_both_cases(f) for f in ft)
        if ALL_FILES not in ft:
            ft = ft + (ALL_FILES,)
    kw = {} if folder else {'file_types': ft}
    if kind == webview.FileDialog.SAVE:
        kw['save_filename'] = save_filename or ''
    try:
        r = win.create_file_dialog(kind, **kw)
    except Exception:            # noqa: BLE001 - no usable GUI dialog: try the desktop's picker
        if WINDOWS:
            raise
        r = native_dialog(kind, save_filename, file_types)
    if not r:
        return None
    return (r,) if isinstance(r, str) else tuple(r)


def native_dialog(kind, save_filename='', file_types=()):
    """zenity / kdialog file picker (Linux and other desktops). -> (path,) or None"""
    import webview
    pats = []
    for f in file_types or ():
        m = re.match(r'^(.*?)\((.*)\)$', f)
        if m:
            pats += [p for p in m.group(2).split(';') if p != '*']
    pats = pats + [p[:2] + p[2:].upper() for p in pats if p.startswith('*.')]
    if shutil.which('zenity'):
        cmd = ['zenity', '--file-selection']
        if kind == webview.FileDialog.SAVE:
            cmd += ['--save', '--confirm-overwrite']
            if save_filename:
                cmd += ['--filename=' + save_filename]
        elif kind == webview.FileDialog.FOLDER:
            cmd += ['--directory']
        if pats and kind != webview.FileDialog.FOLDER:
            cmd += ['--file-filter=' + ' '.join(pats), '--file-filter=All files | *']
    elif shutil.which('kdialog'):
        start = os.path.expanduser('~')
        if kind == webview.FileDialog.SAVE:
            cmd = ['kdialog', '--getsavefilename', os.path.join(start, save_filename or '')]
        elif kind == webview.FileDialog.FOLDER:
            cmd = ['kdialog', '--getexistingdirectory', start]
        else:
            cmd = ['kdialog', '--getopenfilename', start]
        if pats and kind != webview.FileDialog.FOLDER:
            cmd.append(' '.join(pats) + ' | Matching files')
    else:
        raise RuntimeError('No file dialog available: install zenity or kdialog, '
                           'or type the path into the box.')
    p = subprocess.run(cmd, capture_output=True, text=True, env=host_env())
    path = p.stdout.strip()
    return (path,) if p.returncode == 0 and path else None


def open_path(path):
    """Show a folder in the desktop's file manager."""
    if WINDOWS:
        os.startfile(path)          # noqa: S606
    elif MAC:
        subprocess.Popen(['open', path], env=host_env())
    else:
        subprocess.Popen(['xdg-open', path], env=host_env())


def host_env():
    """Environment for starting the user's own programs (PCSX2, flatpak, xdg-open, zenity):
    a frozen Linux build points LD_LIBRARY_PATH at its bundled libraries, which those
    programs must not load - give them the original value back."""
    env = dict(os.environ)
    if getattr(sys, 'frozen', False) and not WINDOWS:
        orig = env.pop('LD_LIBRARY_PATH_ORIG', None)
        if orig is not None:
            env['LD_LIBRARY_PATH'] = orig
        else:
            env.pop('LD_LIBRARY_PATH', None)
        for k in ('QT_PLUGIN_PATH', 'QML2_IMPORT_PATH', 'QTWEBENGINE_DISABLE_SANDBOX'):
            env.pop(k, None)
    return env
