# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['SpyHunter_Studio.py'],
    pathex=[],
    binaries=[('native/shaudio.dll', 'native')],
    datas=[('web', 'web'), ('native/VGMSTREAM-COPYING.txt', 'native')],
    hiddenimports=['shstudio.api'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Spy Hunter Studio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Spy Hunter Studio',
)
