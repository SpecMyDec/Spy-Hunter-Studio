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
  --hidden-import shstudio.api \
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
