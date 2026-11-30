#!/bin/bash
# Build the Linux AppImage (run on Linux, from the repository root or anywhere):
#   pip install -r requirements.txt "pywebview[qt]==6.2.1"
#   scripts/build_appimage.sh
# The program is frozen with PyInstaller and uses Qt WebEngine (bundled), so it does not
# need the system's GTK/WebKit. Result: Spy-Hunter-Studio-<version>-x86_64.AppImage
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
PY="${PYTHON:-python3}"
VER=$("$PY" -c "import re; print(re.search(r\"VERSION = '([^']+)'\", open('app/SpyHunter_Studio.py').read()).group(1))")
echo "Spy Hunter Studio $VER"

# the MC3 audio codec
cc -O2 -shared -fPIC app/native/shaudio.c -o app/native/libshaudio.so

# freeze
cd app
"$PY" -m PyInstaller --noconfirm --clean --windowed --name "Spy Hunter Studio" \
  --distpath "$ROOT/build/dist" --workpath "$ROOT/build/work" \
  --add-data "web:web" \
  --add-binary "native/libshaudio.so:native" \
  --add-data "native/VGMSTREAM-COPYING.txt:native" \
  --hidden-import shstudio.api --hidden-import imageio_ffmpeg \
  --hidden-import webview.platforms.qt --hidden-import qtpy \
  --hidden-import PyQt6.QtWebEngineWidgets --hidden-import PyQt6.QtWebEngineCore \
  --hidden-import PyQt6.QtWebChannel --hidden-import PyQt6.QtNetwork \
  --exclude-module tkinter --exclude-module webview.platforms.gtk \
  SpyHunter_Studio.py
cd "$ROOT"

# AppDir
APPDIR="$ROOT/build/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib"
cp -r "build/dist/Spy Hunter Studio" "$APPDIR/usr/lib/spy-hunter-studio"

# Libraries that must come from the user's system, not from the build machine
# (as the AppImage project's excludelist): the C++ runtime and the graphics, display and
# font stacks. Bundled old copies break newer distros - e.g. Mesa's drivers on Arch /
# CachyOS need a newer libstdc++ ("GLIBCXX_3.4.32 not found"), and then Qt gets no
# OpenGL/EGL and the window never appears. Qt's own libraries (under PyQt6/) stay.
INT="$APPDIR/usr/lib/spy-hunter-studio/_internal"
for pat in 'libstdc++.so*' 'libgcc_s.so*' \
           'libGL.so*' 'libGLX*.so*' 'libGLdispatch.so*' 'libOpenGL.so*' 'libEGL*.so*' 'libGLES*.so*' \
           'libgbm.so*' 'libdrm*.so*' 'libwayland-*.so*' 'libvulkan.so*' \
           'libX11*.so*' 'libxcb*.so*' 'libXau.so*' 'libXdmcp.so*' 'libxkbcommon*.so*' \
           'libfontconfig.so*' 'libfreetype.so*' 'libexpat.so*' \
           'libasound.so*' 'libdbus-1.so*' 'libnss3.so*' 'libnssutil3.so*' 'libsmime3.so*' 'libnspr4.so*' \
           'libplc4.so*' 'libplds4.so*'; do
  # (hash-named files such as libxcb-9065bb12.so are private copies a Python package
  #  ships for itself - Pillow - and must stay)
  find "$INT" -maxdepth 1 -name "$pat" ! -name '*-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f].so*' -print -delete
done
# the audio codec, where the program looks for it (shown in the build log)
mkdir -p "$INT/native"
cp app/native/libshaudio.so "$INT/native/"
ls -l "$INT/native" 
cp app/icon.png "$APPDIR/spy-hunter-studio.png"
cp app/icon.png "$APPDIR/.DirIcon"
cat > "$APPDIR/spy-hunter-studio.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Spy Hunter Studio
Comment=Modding tool for Spy Hunter (PlayStation 2)
Exec=spy-hunter-studio
Icon=spy-hunter-studio
Categories=Game;Utility;
Terminal=false
EOF
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
# Qt WebEngine's sandbox needs a setuid helper an AppImage cannot carry
HERE="$(dirname "$(readlink -f "$0")")"
export QTWEBENGINE_DISABLE_SANDBOX=1
# Wayland when it works, else X11 (XWayland)
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-wayland;xcb}"
# SHS_SOFTWARE=1: draw without the GPU (for machines whose graphics driver will not load)
if [ -n "${SHS_SOFTWARE:-}" ]; then
  export QTWEBENGINE_CHROMIUM_FLAGS="${QTWEBENGINE_CHROMIUM_FLAGS:-} --disable-gpu"
  export QT_QUICK_BACKEND=software LIBGL_ALWAYS_SOFTWARE=1
fi
exec "$HERE/usr/lib/spy-hunter-studio/Spy Hunter Studio" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# pack
TOOL="$ROOT/build/appimagetool"
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
OUT="Spy-Hunter-Studio-$VER-x86_64.AppImage"
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$APPDIR" "$OUT"
echo "built $OUT"
