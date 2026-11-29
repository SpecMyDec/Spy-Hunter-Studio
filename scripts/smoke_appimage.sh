#!/bin/bash
# Start an AppImage once on a virtual display: the page must boot and reach Python, and
# the log must not show the host's graphics stack failing to load (the 1.3.2 AppImage
# carried an old libstdc++ that broke Mesa on current distros such as Arch / CachyOS).
#   scripts/smoke_appimage.sh Spy-Hunter-Studio-x.y.z-x86_64.AppImage
set -uo pipefail
APP="$(readlink -f "$1")"
chmod +x "$APP"
export SHS_SMOKE=1
export QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox"
timeout 240 xvfb-run -a -s "-screen 0 1600x1000x24" "$APP" --appimage-extract-and-run > smoke.log 2>&1
code=$?
cat smoke.log
echo "exit code $code"
fail=0
grep -q "SMOKE OK" smoke.log || { echo "::error::the page did not boot / reach Python"; fail=1; }
if grep -E "GLIBCXX_[0-9.]+' not found|GLIBC_[0-9.]+' not found|Failed to get system egl display|Fontconfig error" smoke.log; then
  echo "::error::the host's libraries failed to load inside the AppImage (see above)"
  fail=1
fi
exit $fail
