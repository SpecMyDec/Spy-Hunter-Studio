"""Satcom (formerly Spy Hunter Studio) - modding tool for Spy Hunter (PS2, USA).

Run:  python SpyHunter_Studio.py
"""
import os
import sys

APP_NAME = 'Satcom'
VERSION = '1.23.0'


def app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def res_dir():
    return getattr(sys, '_MEIPASS', app_dir())


def workspace_dir():
    """Where mods and settings live. Next to the program (portable) - except inside an
    AppImage, which is mounted read-only: there it is the user's data folder."""
    if os.environ.get('APPIMAGE'):
        base = os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'), '.local', 'share')
        old = os.path.join(base, 'Spy Hunter Studio', 'workspace')   # the app's name before 1.16
        return old if os.path.isdir(old) else os.path.join(base, APP_NAME, 'workspace')
    return os.path.join(app_dir(), 'workspace')


def _smoke_test(win):
    """SHS_SMOKE=1 (used by the AppImage build): wait for the page to boot and the Python
    bridge to answer, print the result, then close. Exit code 0 only on success."""
    import time
    ok, info = False, ''
    for _ in range(60):
        time.sleep(1)
        try:
            r = win.evaluate_js("(typeof BOOTED !== 'undefined' && BOOTED && typeof STATE === 'object' && STATE)"
                                " ? 'booted ' + (document.getElementById('engineInfo') || {}).textContent : 'waiting'")
        except Exception as ex:     # noqa: BLE001
            r = f'error {ex}'
        info = str(r)
        if info.startswith('booted'):
            ok = True
            break
    # the libraries the pages need: images (Pillow), arrays (numpy), the audio codec
    try:
        from PIL import Image
        import numpy as np
        from shstudio import audio
        Image.fromarray(np.zeros((4, 4, 4), np.uint8)).convert('RGB').tobytes()
        audio._native()
        info += ' | pillow, numpy, audio codec ok'
    except Exception as ex:     # noqa: BLE001
        ok = False
        info += f' | library check failed: {ex!r}'
    print('SMOKE', 'OK' if ok else 'FAIL', info, flush=True)
    os.environ['SHS_SMOKE_RESULT'] = '0' if ok else '1'
    win.destroy()


def _theme_bg(ws):
    """The window colour before the page paints: the saved theme's background."""
    import json
    import re
    try:
        with open(os.path.join(ws, 'settings.json'), encoding='utf-8') as f:
            t = json.load(f).get('theme') or {}
        bg = (t.get('c') or {}).get('bg') or {'spyhunter': '#030c1a', 'satcom': '#06120e'}.get(t.get('base'), '')
        if re.fullmatch(r'#[0-9a-fA-F]{6}', bg or ''):
            return bg
    except (OSError, ValueError, AttributeError):
        pass
    return '#1e2124'


def main():
    import webview
    sys.path.insert(0, res_dir())
    from shstudio.api import Api

    class StudioApi(Api):
        def version(self):
            return VERSION

        def start_page(self):
            # test hook: SHS_START=levels3d opens the Levels page in 3D
            return os.environ.get('SHS_START', '')

    ws = workspace_dir()
    os.makedirs(ws, exist_ok=True)
    api = StudioApi(ws)
    x = y = None
    pos = os.environ.get('SHS_WINDOW_POS')   # "x,y" - used by tests to open on a side monitor
    if pos:
        x, y = (int(v) for v in pos.split(','))
    w, h = 1440, 900
    size = os.environ.get('SHS_WINDOW_SIZE')
    if size:
        w, h = (int(v) for v in size.split(','))
    win = webview.create_window(f'{APP_NAME} {VERSION}', os.path.join(res_dir(), 'web', 'index.html'),
                                js_api=api, width=w, height=h, min_size=(1000, 640), x=x, y=y,
                                background_color=_theme_bg(ws))
    api._set_window(win)
    kw = {}
    if getattr(sys, 'frozen', False) and sys.platform.startswith('linux'):
        kw['gui'] = 'qt'            # the Linux build bundles Qt WebEngine (no system GTK/WebKit needed)
    smoke = os.environ.get('SHS_SMOKE')
    webview.start(_smoke_test if smoke else None, (win,) if smoke else (), debug=bool(os.environ.get('SHS_DEBUG')),
                  http_server=True, **kw)
    if smoke:
        sys.exit(int(os.environ.get('SHS_SMOKE_RESULT', '1')))


if __name__ == '__main__':
    main()
