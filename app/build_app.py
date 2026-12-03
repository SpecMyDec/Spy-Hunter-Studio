#!/usr/bin/env python3
"""Freeze Satcom (formerly Spy Hunter Studio) into a folder app with PyInstaller.

    ..\\.venv\\Scripts\\python.exe build_app.py            build + self-test
    ..\\.venv\\Scripts\\python.exe build_app.py --install  also copy to the install folder

Output: dist/Satcom/Satcom.exe (+ a zip next to it).
The workspace folder (settings + modded files) sits next to the exe and is
never part of the build, so installing over an old copy keeps your mods.
"""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'Satcom'
# the install folder keeps its old name: the workspace (settings + mods) lives in it
INSTALL = os.path.join(os.path.dirname(HERE), 'Spy Hunter Studio')
OLD_EXE = 'Spy Hunter Studio.exe'      # the program's name before 1.16


def check_js():
    """Syntax-check the UI scripts (a syntax error silently kills a whole page)."""
    import shutil as _sh
    node = _sh.which('node')
    if not node:
        print('node not found: skipping the JavaScript syntax check')
        return
    for f in os.listdir(os.path.join(HERE, 'web')):
        if f.endswith('.js') and not f.startswith(('three', 'Orbit', 'Transform')):
            r = subprocess.run([node, '--check', os.path.join(HERE, 'web', f)], capture_output=True, text=True)
            if r.returncode:
                raise SystemExit(f'JavaScript syntax error in {f}: {r.stderr}')
    print('JavaScript syntax ok')


def run_tests():
    sys.path.insert(0, HERE)
    import tests
    tests.main()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--install', action='store_true')
    ap.add_argument('--skip-tests', action='store_true')
    a = ap.parse_args()
    if not a.skip_tests:
        check_js()
        run_tests()
    sep = ';'
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed',
           '--name', NAME, '--distpath', os.path.join(HERE, 'dist'), '--workpath', os.path.join(HERE, 'build'),
           '--add-data', f'web{sep}web', '--hidden-import', 'shstudio.api', '--hidden-import', 'imageio_ffmpeg',
           '--add-binary', f'native/shaudio.dll{sep}native', '--add-data', f'native/VGMSTREAM-COPYING.txt{sep}native',
           '--exclude-module', 'tkinter', 'SpyHunter_Studio.py']
    icon = os.path.join(HERE, 'icon.ico')
    if os.path.isfile(icon):
        cmd[4:4] = ['--icon', icon]
    subprocess.check_call(cmd, cwd=HERE)
    out = os.path.join(HERE, 'dist', NAME)
    sys.path.insert(0, HERE)
    from SpyHunter_Studio import VERSION
    z = shutil.make_archive(os.path.join(HERE, 'dist', f'Satcom-{VERSION}'), 'zip', os.path.join(HERE, 'dist'), NAME)
    print('built', out, '\nzip', z)
    if a.install:
        os.makedirs(INSTALL, exist_ok=True)
        for item in os.listdir(out):
            s, d = os.path.join(out, item), os.path.join(INSTALL, item)
            if os.path.isdir(s):
                if os.path.isdir(d):
                    shutil.rmtree(d)
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
        old = os.path.join(INSTALL, OLD_EXE)
        if os.path.isfile(old):
            os.remove(old)   # it would start the new files under the old name
        shutil.rmtree(out)   # only the installed copy remains to be opened
        print('installed to', INSTALL)


if __name__ == '__main__':
    main()
