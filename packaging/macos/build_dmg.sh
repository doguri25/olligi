#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

echo "[1/4] 아이콘 생성..."
uv run python packaging/generate_icons.py

echo "[2/4] PyInstaller 번들 빌드 (arm64)..."
PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-/tmp/pyinstaller-cache}" PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run pyinstaller --noconfirm --clean packaging/olligi.spec

APP_PATH="$ROOT_DIR/dist/올리기도우미.app"
BIN_PATH="$APP_PATH/Contents/MacOS/olligi"

echo "[3/4] 번들 스모크 테스트..."
"$BIN_PATH" --version
OLLIGI_INMEMORY_KEYRING=1 QT_QPA_PLATFORM=offscreen "$BIN_PATH" --self-check

echo "[4/4] DMG 생성..."
STAGE_DIR="$ROOT_DIR/build/dmg_stage"
DMG_PATH="$ROOT_DIR/dist/Olligi-macos-arm64.dmg"
rm -rf "$STAGE_DIR" "$DMG_PATH"
mkdir -p "$STAGE_DIR"
cp -R "$APP_PATH" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"

hdiutil create -volname "올리기도우미" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH"
rm -rf "$STAGE_DIR"
ls -lh "$DMG_PATH"
echo "DONE: $DMG_PATH"
