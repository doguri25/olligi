"""Google Apps Script(GAS) 프로젝트 배포 및 트리거 설정 브라우저 보조."""

from __future__ import annotations

import sys
from pathlib import Path

from olligi.browser.chrome_manager import ChromeManager
from olligi.browser.safety_guard import load_selectors


def get_gas_source_dir() -> Path:
    candidates = [Path(__file__).resolve().parents[2] / "gas"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "gas")
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


class GasDeployAssistant:
    def __init__(self, chrome: ChromeManager) -> None:
        self.chrome = chrome
        self.selectors = load_selectors().get("gas", {})

    def open_apps_script_home(self) -> None:
        url = self.selectors.get("home_url", "https://script.google.com/home")
        self.chrome.open_in_real_chrome(url)

    def read_gas_bundle(self) -> dict[str, str]:
        gas_dir = get_gas_source_dir()
        files: dict[str, str] = {}
        if not gas_dir.exists():
            return files
        for p in sorted(gas_dir.iterdir()):
            if p.suffix in (".gs", ".json"):
                files[p.name] = p.read_text(encoding="utf-8")
        return files
