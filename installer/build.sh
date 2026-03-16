#!/usr/bin/env bash
# build.sh — Build OzoneMaster distributable with PyInstaller
#
# Usage:
#   bash build.sh              — build for current platform
#   bash build.sh --onefile    — single-exe build (slower startup)
#
# Output:
#   dist/OzoneMaster/    (folder mode, default)
#   dist/OzoneMaster.exe (--onefile on Windows)
#
# Requirements:
#   pip install pyinstaller PySide6 psutil cryptography pyotp qrcode

set -euo pipefail

APP="OzoneMaster"
ENTRY="main.py"
ICON_WIN="assets/icons/ozonemaster.ico"
ICON_LIN="assets/icons/ozonemaster.png"

EXTRA_FLAGS=""
if [[ "${1:-}" == "--onefile" ]]; then
    EXTRA_FLAGS="--onefile"
else
    EXTRA_FLAGS="--onedir"
fi

# Detect platform
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" ]]; then
    ICON_FLAG="--icon=${ICON_WIN}"
    WIN_FLAG="--uac-admin"          # Request UAC elevation on launch
else
    ICON_FLAG="--icon=${ICON_LIN}"
    WIN_FLAG=""
fi

echo "[build] Cleaning previous build…"
rm -rf build dist

echo "[build] Running PyInstaller…"
pyinstaller \
    ${EXTRA_FLAGS} \
    --name "${APP}" \
    ${ICON_FLAG} \
    ${WIN_FLAG} \
    --windowed \
    --noconfirm \
    --add-data "assets:assets" \
    --add-data "src:src" \
    --hidden-import "PySide6.QtSvg" \
    --hidden-import "PySide6.QtPrintSupport" \
    --hidden-import "cryptography" \
    --hidden-import "pyotp" \
    --hidden-import "qrcode" \
    --hidden-import "psutil" \
    "${ENTRY}"

echo "[build] Build complete → dist/${APP}/"
