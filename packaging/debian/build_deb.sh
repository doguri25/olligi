#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

VERSION="1.5.2"
ARCH="$(dpkg --print-architecture)"
PKG_DIR="$ROOT_DIR/packaging/debian/build/olligi_${VERSION}_${ARCH}"
OUT_DEB="$ROOT_DIR/dist/olligi_${VERSION}_${ARCH}.deb"

echo "[1/4] 아이콘 생성..."
uv run python packaging/generate_icons.py

echo "[2/4] PyInstaller 번들 빌드 ($ARCH)..."
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run pyinstaller --noconfirm --clean packaging/olligi.spec

echo "[3/4] 번들 스모크 테스트..."
OLLIGI_INMEMORY_KEYRING=1 QT_QPA_PLATFORM=offscreen "$ROOT_DIR/dist/olligi/olligi" --version
OLLIGI_INMEMORY_KEYRING=1 QT_QPA_PLATFORM=offscreen "$ROOT_DIR/dist/olligi/olligi" --self-check

echo "[4/4] .deb 패키지 조립..."
rm -rf "$PKG_DIR" "$OUT_DEB"
mkdir -p "$PKG_DIR/DEBIAN" \
         "$PKG_DIR/opt/olligi" \
         "$PKG_DIR/usr/bin" \
         "$PKG_DIR/usr/share/applications" \
         "$PKG_DIR/usr/share/icons/hicolor/256x256/apps" \
         "$PKG_DIR/usr/lib/systemd/user"

cp -R "$ROOT_DIR/dist/olligi/"* "$PKG_DIR/opt/olligi/"
cp "$ROOT_DIR/packaging/assets/olligi.png" "$PKG_DIR/usr/share/icons/hicolor/256x256/apps/olligi.png"

cat > "$PKG_DIR/usr/bin/olligi" <<'EOF'
#!/usr/bin/env bash
exec /opt/olligi/olligi "$@"
EOF
chmod 755 "$PKG_DIR/usr/bin/olligi"

cat > "$PKG_DIR/usr/share/applications/olligi.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=올리기도우미
GenericName=Instagram Auto Poster
Comment=Google Drive 기반 인스타그램 자동 작성 및 예약 업로드 앱
Exec=/opt/olligi/olligi
Icon=olligi
Terminal=false
Categories=Utility;Network;
EOF

cat > "$PKG_DIR/usr/lib/systemd/user/olligi.service" <<'EOF'
[Unit]
Description=올리기도우미 (Olligi) Instagram Auto Poster
After=graphical-session.target

[Service]
ExecStart=/opt/olligi/olligi
Restart=on-failure

[Install]
WantedBy=default.target
EOF

cat > "$PKG_DIR/DEBIAN/control" <<EOF
Package: olligi
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: libxcb-cursor0, libxkbcommon-x11-0, libgl1, libsecret-1-0, libnss3
Maintainer: doguri25 <https://github.com/doguri25/olligi>
Description: 올리기도우미 - Google Drive 기반 인스타그램 자동 작성 및 예약 업로드 데스크톱 앱
EOF

dpkg-deb --build "$PKG_DIR" "$OUT_DEB"
ls -lh "$OUT_DEB"
echo "DONE: $OUT_DEB"
