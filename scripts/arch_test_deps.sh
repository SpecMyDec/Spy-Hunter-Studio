#!/bin/bash
# Packages an Arch Linux container needs to start the AppImage on a virtual display:
# what a normal desktop already has (Mesa, fonts, X/xcb, NSS, ...).
set -euo pipefail
pacman -Syu --noconfirm --needed \
  github-cli xorg-server-xvfb xorg-xauth mesa libglvnd fontconfig freetype2 ttf-dejavu \
  nss libxkbcommon libxkbcommon-x11 xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms \
  xcb-util-renderutil libxcomposite libxdamage libxrandr libxtst libxkbfile alsa-lib dbus \
  wayland libdrm which
