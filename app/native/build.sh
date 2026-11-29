#!/bin/sh
# Build the MC3 audio codec for Linux / macOS (the Studio also does this by itself
# the first time it needs it, when a C compiler is installed).
cd "$(dirname "$0")"
if [ "$(uname)" = "Darwin" ]; then
  cc -O2 -dynamiclib shaudio.c -o libshaudio.dylib
else
  cc -O2 -shared -fPIC shaudio.c -o libshaudio.so
fi
