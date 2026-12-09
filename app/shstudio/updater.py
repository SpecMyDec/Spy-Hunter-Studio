"""Home > Check for updates: the newest GitHub release of Satcom against this app's version
(like the RDR Modding Studio's). On Yes the release zip is downloaded (checked against a
published .sha256 when the release has one), unpacked, and copied over this app's folder by
a small PowerShell script once this app has closed, which then opens the new one. The
workspace (mods, settings) lives in the app's folder but is not in the zip, so it stays.
Nothing about the user goes with the requests (a generic User-Agent, no other data).

Windows only for the in-place update; elsewhere (the Linux AppImage) the release page is
offered instead."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import ssl

try:
    import certifi                      # Mozilla's root list, shipped with the app
except ImportError:                     # pragma: no cover
    certifi = None

REPO = 'SpecMyDec/Spy-Hunter-Studio'
UA = 'Satcom-updater'
EXE = 'Satcom.exe'
ZIP_DIR = 'Satcom'                      # the folder inside the release zip


def _context():
    """Windows' own roots plus certifi's: Windows fetches a missing root only when a browser
    asks for it, so on some PCs the root under GitHub's certificate is not there yet and
    Python's check fails (CERTIFICATE_VERIFY_FAILED)."""
    ctx = ssl.create_default_context()
    if certifi is not None:
        try:
            ctx.load_verify_locations(certifi.where())
        except (OSError, ssl.SSLError):
            pass
    return ctx


def _open(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout, context=_context())


def _vt(v):
    return tuple(int(x) for x in re.findall(r'\d+', v or '')[:4]) or (0,)


class UpdateMixin:
    _update = None
    _update_progress = None

    def _app_version(self):
        try:
            return self.version()
        except Exception:      # noqa: BLE001
            return '0'

    def check_update(self):
        cur = self._app_version()
        try:
            req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/releases/latest',
                                         headers={'User-Agent': UA, 'Accept': 'application/vnd.github+json'})
            with _open(req, 20) as r:
                rel = json.load(r)
        except Exception as ex:      # noqa: BLE001
            return {'ok': False, 'error': f'GitHub could not be reached: {ex}', 'current': cur}
        latest = (rel.get('tag_name') or '').lstrip('vV')
        assets = rel.get('assets') or []
        zipa = next((a for a in assets if re.fullmatch(r'Satcom-[\d.]+\.zip', a.get('name', ''))), None)
        sha = next((a for a in assets if zipa and a.get('name') == zipa['name'] + '.sha256'), None)
        newer = _vt(latest) > _vt(cur)
        can = sys.platform == 'win32' and bool(getattr(sys, 'frozen', False))
        UpdateMixin._update = {'version': latest, 'zip': zipa, 'sha': sha} if (newer and zipa) else None
        return {'ok': True, 'current': cur, 'latest': latest, 'newer': newer, 'has_download': bool(zipa),
                'notes': (rel.get('body') or '')[:6000], 'url': rel.get('html_url') or '',
                'size': (zipa or {}).get('size') or 0, 'can_update': can,
                'why_not': '' if can else ('Updating in place works in the Windows app; download the new version from GitHub.'
                                           if sys.platform != 'win32' else 'Updating works in the packaged app only (this is running from source).')}

    def update_progress(self):
        return UpdateMixin._update_progress or {}

    def open_release_page(self, url=''):
        import webbrowser
        webbrowser.open(url or f'https://github.com/{REPO}/releases/latest')
        return True

    def apply_update(self):
        """Download, check and unpack the release check_update found, then close this app;
        the updater script copies it over this app's folder and opens it again."""
        up = UpdateMixin._update
        if not up:
            return {'ok': False, 'error': 'Check for updates first.'}
        if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
            return {'ok': False, 'error': 'Updating in place works in the packaged Windows app only.'}
        install = os.path.dirname(os.path.abspath(sys.executable))
        try:                                            # can this folder be written? (Program Files cannot)
            probe = os.path.join(install, '.update_probe')
            with open(probe, 'w') as fh:
                fh.write('x')
            os.remove(probe)
        except OSError as ex:
            return {'ok': False, 'error': f"The app's folder cannot be written ({ex}): move Satcom to a folder of yours, "
                                          'or download the update from GitHub.'}
        work = os.path.join(tempfile.gettempdir(), f'satcom_update_{up["version"]}')
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        zpath = os.path.join(work, up['zip']['name'])
        hdr = {'User-Agent': UA, 'Accept': 'application/octet-stream'}
        try:
            total = int(up['zip'].get('size') or 0)
            UpdateMixin._update_progress = {'stage': 'download', 'done': 0, 'total': total}
            with _open(urllib.request.Request(up['zip']['browser_download_url'], headers=hdr), 60) as r, open(zpath, 'wb') as out:
                h = hashlib.sha256()
                while True:
                    buf = r.read(1 << 16)
                    if not buf:
                        break
                    out.write(buf)
                    h.update(buf)
                    UpdateMixin._update_progress = {'stage': 'download', 'done': out.tell(), 'total': total}
            if total and os.path.getsize(zpath) != total:
                raise ValueError('the download is incomplete')
            if up.get('sha'):
                with _open(urllib.request.Request(up['sha']['browser_download_url'], headers=hdr), 30) as r:
                    want = r.read().decode('ascii', 'replace').split()[0].lower()
                if want != h.hexdigest():
                    raise ValueError('the download does not match its published checksum')
            UpdateMixin._update_progress = {'stage': 'unpack'}
            import zipfile
            with zipfile.ZipFile(zpath) as z:
                z.extractall(work)
            src = os.path.join(work, ZIP_DIR)
            if not os.path.isfile(os.path.join(src, EXE)):
                raise ValueError(f'the download has no {EXE} in it')
        except Exception as ex:      # noqa: BLE001
            UpdateMixin._update_progress = {'stage': 'failed', 'error': str(ex)}
            return {'ok': False, 'error': f'The update could not be downloaded: {ex}. Nothing was changed.'}
        exe = os.path.join(install, os.path.basename(sys.executable))
        script = os.path.join(work, 'update.ps1')
        log = os.path.join(work, 'update.log')

        def q(p):
            return "'" + p.replace("'", "''") + "'"
        with open(script, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join([
                f'Start-Transcript -Path {q(log)} -Force | Out-Null',
                f'$p = {os.getpid()}',
                'for ($i = 0; $i -lt 120; $i++) { if (-not (Get-Process -Id $p -ErrorAction SilentlyContinue)) '
                '{ break }; Start-Sleep -Milliseconds 500 }',
                'Start-Sleep -Seconds 1',
                f'robocopy {q(src)} {q(install)} /E /R:10 /W:1 /NFL /NDL /NP',
                f"if ($LASTEXITCODE -ge 8) {{ Write-Output 'copy failed'; Stop-Transcript; Start-Process -FilePath {q(exe)}; exit 1 }}",
                f'Start-Process -FilePath {q(exe)}',
                'Stop-Transcript | Out-Null',
                'Start-Sleep -Seconds 3',
                f'Remove-Item -LiteralPath {q(src)} -Recurse -Force -ErrorAction SilentlyContinue',
                f'Remove-Item -LiteralPath {q(zpath)} -Force -ErrorAction SilentlyContinue',
            ]) + '\n')
        cmd = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', script]
        # a hidden console (PowerShell started detached never ran its script), out of this app's job so
        # the updater outlives the app it replaces
        flags = 0x08000000 | 0x00000200                 # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        quiet = dict(close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            subprocess.Popen(cmd, creationflags=flags | 0x01000000, **quiet)   # CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            subprocess.Popen(cmd, creationflags=flags, **quiet)
        UpdateMixin._update_progress = {'stage': 'restart'}

        def close_soon():
            time.sleep(1.0)
            try:
                self._win.destroy()
            except Exception:      # noqa: BLE001
                pass
            time.sleep(2.0)
            os._exit(0)
        threading.Thread(target=close_soon, daemon=True).start()
        return {'ok': True, 'version': up['version']}
