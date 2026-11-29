"""Spy Hunter Studio - modding tool for Spy Hunter (PS2, USA).

Run:  python SpyHunter_Studio.py
"""
import os
import sys

VERSION = '1.3.1'


def app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def res_dir():
    return getattr(sys, '_MEIPASS', app_dir())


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

    api = StudioApi(os.path.join(app_dir(), 'workspace'))
    x = y = None
    pos = os.environ.get('SHS_WINDOW_POS')   # "x,y" - used by tests to open on a side monitor
    if pos:
        x, y = (int(v) for v in pos.split(','))
    w, h = 1440, 900
    size = os.environ.get('SHS_WINDOW_SIZE')
    if size:
        w, h = (int(v) for v in size.split(','))
    win = webview.create_window(f'Spy Hunter Studio {VERSION}', os.path.join(res_dir(), 'web', 'index.html'),
                                js_api=api, width=w, height=h, min_size=(1000, 640), x=x, y=y,
                                background_color='#1e2124')
    api._set_window(win)
    webview.start(debug=bool(os.environ.get('SHS_DEBUG')), http_server=True)


if __name__ == '__main__':
    main()
