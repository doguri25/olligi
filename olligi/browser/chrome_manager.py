"""OS별 시스템 Google Chrome 탐지, 전용 프로필 실행 및 CDP 연결 관리자."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from olligi.core.config import ChromeConfig, get_app_home, get_default_chrome_profile_dir
from olligi.core.models import ChromeMode
from olligi.providers.base import ProviderUnavailableError


def detect_chrome_executable(custom_path: str = "") -> Path | None:
    """macOS / Windows / Debian Linux에서 시스템 Google Chrome 실행 파일 경로를 찾는다."""
    if custom_path:
        p = Path(custom_path).expanduser()
        if p.exists():
            return p

    system = platform.system()
    candidates: list[str] = []
    if system == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    elif system == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        candidates = [
            str(Path(prog) / "Google/Chrome/Application/chrome.exe"),
            str(Path(prog86) / "Google/Chrome/Application/chrome.exe"),
            str(Path(local_app) / "Google/Chrome/Application/chrome.exe") if local_app else "",
        ]
    else:  # Linux
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            found = shutil.which(name)
            if found:
                return Path(found)
        candidates = ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"]

    for item in candidates:
        if item and Path(item).exists():
            return Path(item)
    return None


class ChromeManager:
    """전용 persistent Chrome 프로필 실행 또는 디버깅 포트 Chrome CDP 연결을 관리한다."""

    def __init__(self, config: ChromeConfig) -> None:
        self.config = config
        self._proc: subprocess.Popen[bytes] | None = None

    @property
    def cdp_url(self) -> str:
        return f"http://127.0.0.1:{self.config.debug_port}"

    def profile_dir(self) -> Path:
        if self.config.profile_dir:
            p = Path(self.config.profile_dir).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
        return get_default_chrome_profile_dir()

    def is_cdp_alive(self, timeout: float = 1.5) -> bool:
        try:
            resp = httpx.get(f"{self.cdp_url}/json/version", timeout=timeout)
            return resp.status_code == 200 and "webSocketDebuggerUrl" in resp.text
        except Exception:
            return False

    def launch_chrome(self, start_url: str = "about:blank", headless: bool = False) -> None:
        if self.is_cdp_alive():
            return
        if self.config.mode == ChromeMode.ATTACH_PORT:
            raise ProviderUnavailableError(
                f"디버깅 포트({self.config.debug_port})에 실행 중인 Chrome이 없습니다. "
                "런처로 Chrome을 먼저 실행하거나 전용 프로필 모드를 사용하세요."
            )
        chrome_bin = detect_chrome_executable(self.config.executable_path)
        if not chrome_bin:
            raise ProviderUnavailableError(
                "Google Chrome을 찾을 수 없습니다. Chrome을 설치하거나 설정에서 실행 경로를 지정해 주세요."
            )
        args = [
            str(chrome_bin),
            f"--remote-debugging-port={self.config.debug_port}",
            f"--user-data-dir={self.profile_dir()}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if headless:
            args.append("--headless=new")
        args.append(start_url)
        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=(platform.system() != "Windows"),
        )
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self.is_cdp_alive():
                return
            time.sleep(0.4)
        raise ProviderUnavailableError(
            f"Chrome CDP 포트({self.config.debug_port}) 응답 대기 시간이 초과되었습니다."
        )

    def ensure_connected(self, start_url: str = "about:blank") -> None:
        if not self.is_cdp_alive():
            self.launch_chrome(start_url=start_url, headless=self.config.headless_for_web_ai)

    def open_url(self, url: str) -> None:
        """전용 Chrome을 띄워 지정 URL을 사용자에게 표시한다 (로그인/초기 설정/수동 복구용)."""
        self.ensure_connected(start_url=url)
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                browser = pw.chromium.connect_over_cdp(self.cdp_url)
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                page.bring_to_front()
        except Exception:
            # CDP 연결이 일시 불가하면 OS 기본 URL 열기로 fallback
            import webbrowser

            webbrowser.open(url)

    def run_with_page(self, url: str, callback: Any, timeout_ms: int = 30_000) -> Any:
        """CDP 연결된 Chrome에서 새 탭을 열어 콜백을 실행하고 안전하게 탭을 정리한다."""
        self.ensure_connected(start_url="about:blank")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ProviderUnavailableError(f"Playwright 패키지 로드 실패: {exc}") from exc

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(self.cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                return callback(page)
            finally:
                try:
                    page.close()
                except Exception:
                    pass

    def create_debug_launcher_script(self) -> Path:
        """고급 모드(ATTACH_PORT) 사용자를 위한 OS별 Chrome 디버깅 실행 스크립트 생성."""
        chrome_bin = detect_chrome_executable(self.config.executable_path)
        exe = str(chrome_bin) if chrome_bin else "google-chrome"
        launcher_dir = get_app_home() / "launchers"
        launcher_dir.mkdir(parents=True, exist_ok=True)
        port = self.config.debug_port
        prof = self.profile_dir()
        if platform.system() == "Windows":
            script = launcher_dir / "launch_chrome_debug.bat"
            script.write_text(
                f'@echo off\r\nstart "" "{exe}" --remote-debugging-port={port} --user-data-dir="{prof}"\r\n',
                encoding="utf-8",
            )
        else:
            script = launcher_dir / "launch_chrome_debug.sh"
            script.write_text(
                f'#!/usr/bin/env bash\n"{exe}" --remote-debugging-port={port} --user-data-dir="{prof}" &\n',
                encoding="utf-8",
            )
            script.chmod(0o755)
        return script
