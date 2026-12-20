# -*- mode: python ; coding: utf-8 -*-
"""올리기도우미 (Olligi) 크로스 플랫폼 PyInstaller --onedir 스펙."""

import platform
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ENTRY = str(ROOT / "olligi" / "main.py")
ASSETS = ROOT / "packaging" / "assets"

datas = [
    (str(ROOT / "olligi" / "browser" / "selectors.json"), "olligi/browser"),
    (str(ROOT / "gas"), "gas"),
]
datas += collect_data_files("playwright")
datas += collect_data_files("tzdata")

hiddenimports = [
    "PySide6.QtSvg",
    "keyring.backends.macOS",
    "keyring.backends.Windows",
    "keyring.backends.SecretService",
    "keyring.backends.chainer",
    "tzdata",
    "pillow_heif",
    "apscheduler.triggers.cron",
    "apscheduler.executors.pool",
    "apscheduler.jobstores.memory",
]
hiddenimports += collect_submodules("olligi")

excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "pytest",
    "respx",
    "pydoc",
    "unittest",
    "tkinter",
]

system = platform.system()
icon_file = None
if system == "Darwin" and (ASSETS / "olligi.icns").exists():
    icon_file = str(ASSETS / "olligi.icns")
elif system == "Windows" and (ASSETS / "olligi.ico").exists():
    icon_file = str(ASSETS / "olligi.ico")
elif (ASSETS / "olligi.png").exists():
    icon_file = str(ASSETS / "olligi.png")

a = Analysis(
    [ENTRY],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="olligi",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="olligi",
)

if system == "Darwin":
    app = BUNDLE(
        coll,
        name="올리기도우미.app",
        icon=icon_file,
        bundle_identifier="com.doguri.olligi",
        info_plist={
            "CFBundleName": "올리기도우미",
            "CFBundleDisplayName": "올리기도우미",
            "CFBundleShortVersionString": "1.5.1",
            "CFBundleVersion": "1.5.1",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "NSDownloadsFolderUsageDescription": "Google Drive 연결에 필요한 OAuth 클라이언트 JSON(client_secret*.json)을 다운로드 폴더에서 찾습니다.",
        },
    )
