"""Playwright 내장 브라우저(Chromium) & 외장 시스템 Google Chrome 제어 관리자."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from olligi.core.config import (
    ChromeConfig,
    get_app_home,
    get_builtin_browsers_dir,
    get_builtin_profile_dir,
    get_default_chrome_profile_dir,
)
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


def open_in_real_chrome(url: str, custom_path: str = "") -> bool:
    """사용자가 실제 로그인 중인 기존 Google Chrome에 새 탭으로 URL을 연다 (--user-data-dir 미지정)."""
    system = platform.system()
    try:
        if system == "Darwin":
            has_chrome = (
                Path("/Applications/Google Chrome.app").exists()
                or (Path.home() / "Applications/Google Chrome.app").exists()
                or detect_chrome_executable(custom_path) is not None
            )
            if has_chrome:
                subprocess.Popen(
                    ["open", "-a", "Google Chrome", url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
        else:
            chrome_bin = detect_chrome_executable(custom_path)
            if chrome_bin is not None:
                subprocess.Popen(
                    [str(chrome_bin), url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=(system != "Windows"),
                )
                return True
    except Exception:
        pass
    import webbrowser

    return bool(webbrowser.open(url))


REMOTE_DEBUGGING_PAGE = "chrome://inspect/#remote-debugging"
REAL_CHROME_ALLOW_TIMEOUT_MS = 120_000  # Chrome의 '원격 디버깅 허용' 대화상자를 사용자가 누를 시간
REAL_CHROME_OFF_MSG = (
    "사용 중인 Chrome의 원격 디버깅이 꺼져 있습니다. Chrome 주소창에 chrome://inspect/#remote-debugging 을 입력해 "
    "원격 디버깅을 켜고 다시 시도해 주세요 (다 쓴 뒤 같은 화면에서 끌 수 있습니다)."
)


def real_chrome_user_data_dir() -> Path:
    """사용자가 평소 쓰는 시스템 Google Chrome의 기본 사용자 데이터 폴더."""
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library/Application Support/Google/Chrome"
    if system == "Windows":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Google/Chrome/User Data"
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "google-chrome"


def real_chrome_ws_endpoint(user_data_dir: Path | None = None) -> str | None:
    """chrome://inspect에서 원격 디버깅을 켠 실행 중인 Chrome의 CDP 주소. 꺼져 있거나 Chrome이 없으면 None."""
    try:
        lines = (user_data_dir or real_chrome_user_data_dir()).joinpath("DevToolsActivePort").read_text().split()
        port, path = int(lines[0]), lines[1]
        # 비정상 종료로 남은 파일 걸러내기 (TCP 연결만, CDP 세션은 열지 않음)
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            pass
    except (OSError, ValueError, IndexError):
        return None
    return f"ws://127.0.0.1:{port}{path}"


def _raise_if_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ProviderUnavailableError("Chrome 작업이 취소되었습니다.")


def read_clipboard_text() -> str:
    """백그라운드 스레드에서도 안전하게 동작하는 OS 클립보드 텍스트 읽기 유틸."""
    system = platform.system()
    try:
        if system == "Darwin":
            res = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2.0)
            return res.stdout if res.returncode == 0 else ""
        if system == "Windows":
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                timeout=2.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # 폴링 중 콘솔 창 깜빡임 방지
            )
            return res.stdout if res.returncode == 0 else ""
        for cmd in (
            ["wl-paste", "-n"],
            ["xclip", "-o", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--output"],
        ):
            if shutil.which(cmd[0]):
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=2.0)
                if res.returncode == 0:
                    return res.stdout
    except Exception:
        pass
    return ""


def _playwright_env() -> dict[str, str]:
    """PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD를 제거하고 전용 설치 경로를 주입한 환경변수 dict."""
    env = dict(os.environ)
    env.pop("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", None)
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(get_builtin_browsers_dir())
    return env


def _scan_builtin_chromium_binary(root: Path) -> Path | None:
    if not root.exists():
        return None
    system = platform.system()
    patterns: list[str]
    if system == "Darwin":
        patterns = [
            "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
            "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
            "chromium_headless_shell-*/chrome-mac*/chrome-headless-shell",
        ]
    elif system == "Windows":
        patterns = [
            "chromium-*/chrome-win*/chrome.exe",
            "chromium_headless_shell-*/chrome-win*/headless_shell.exe",
        ]
    else:
        patterns = [
            "chromium-*/chrome-linux*/chrome",
            "chromium_headless_shell-*/chrome-linux*/chrome-headless-shell",
        ]
    for pat in patterns:
        matches = sorted(root.glob(pat), reverse=True)
        for m in matches:
            if m.is_file():
                return m
    return None


_BUILTIN_EXE_CACHE: tuple[str, Path | None] | None = None


def invalidate_builtin_browser_cache() -> None:
    global _BUILTIN_EXE_CACHE
    _BUILTIN_EXE_CACHE = None


def get_builtin_chromium_executable(allow_playwright_probe: bool = False) -> Path | None:
    """Playwright 전용 경로에 설치된 내장 Chromium 실행 파일 경로를 반환한다.

    UI 초기화 및 상태 표시에서는 빠른 파일시스템 스캔 + 캐시(<1ms)만 수행하며,
    무거운 sync_playwright() Node 서브프로세스 프로브는 allow_playwright_probe=True일 때만 실행한다.
    """
    global _BUILTIN_EXE_CACHE
    browsers_dir = get_builtin_browsers_dir()
    dir_key = str(browsers_dir)
    if _BUILTIN_EXE_CACHE is not None and _BUILTIN_EXE_CACHE[0] == dir_key:
        cached = _BUILTIN_EXE_CACHE[1]
        if cached is None or cached.exists():
            return cached

    found = _scan_builtin_chromium_binary(browsers_dir)
    if found is not None:
        _BUILTIN_EXE_CACHE = (dir_key, found)
        return found

    if allow_playwright_probe:
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = dir_key
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                exe = pw.chromium.executable_path
                if exe and Path(exe).exists():
                    p = Path(exe)
                    _BUILTIN_EXE_CACHE = (dir_key, p)
                    return p
        except Exception:
            pass

    _BUILTIN_EXE_CACHE = (dir_key, None)
    return None


def is_builtin_browser_installed() -> bool:
    return get_builtin_chromium_executable(allow_playwright_probe=False) is not None


def install_builtin_browser(progress_callback: Any | None = None) -> Path:
    """Playwright 내장 Chromium을 앱 전용 경로에 다운로드·설치한다 (소스/번들 공통 지원)."""
    try:
        from playwright._impl._driver import compute_driver_executable
    except ImportError as exc:
        raise ProviderUnavailableError(f"Playwright 드라이버를 찾을 수 없습니다: {exc}") from exc

    node_exe, cli_js = compute_driver_executable()
    cmd = [str(node_exe), str(cli_js), "install", "chromium"]
    env = _playwright_env()
    if progress_callback:
        progress_callback("Playwright 내장 Chromium 설치를 시작합니다…")

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.strip()
        if clean:
            tail.append(clean)
            if len(tail) > 20:
                tail.pop(0)
            if progress_callback:
                progress_callback(clean)
    ret = proc.wait()
    if ret != 0:
        detail = "\n".join(tail[-5:])
        raise ProviderUnavailableError(f"내장 Chromium 설치 실패 (코드 {ret}): {detail}")

    invalidate_builtin_browser_cache()
    exe = get_builtin_chromium_executable(allow_playwright_probe=True)
    if not exe:
        raise ProviderUnavailableError("설치는 완료되었지만 Chromium 실행 파일을 찾지 못했습니다.")
    return exe


class ChromeManager:
    """Playwright 내장 Chromium 또는 외장 Google Chrome CDP 연결을 통합 관리한다."""

    def __init__(self, config: ChromeConfig) -> None:
        self.config = config
        self._proc: subprocess.Popen[bytes] | None = None
        self._launch_port: int | None = None

    def _port(self) -> int:
        """앱이 띄우는 브라우저의 CDP 포트. 내 Chrome이 원격 디버깅으로 이미 쓰는 포트면 옆 포트를 쓴다."""
        if self._launch_port and self._proc is not None and self._proc.poll() is None:
            return self._launch_port  # 띄운 브라우저가 살아 있으면 내 Chrome 디버깅을 꺼도 같은 포트 유지
        port = self.config.debug_port
        real = real_chrome_ws_endpoint()
        if self.config.mode != ChromeMode.ATTACH_PORT and real and real.startswith(f"ws://127.0.0.1:{port}/"):
            return port + 1 if port < 65535 else port - 1
        return port

    @property
    def cdp_url(self) -> str:
        if self.is_real_chrome_mode():
            return real_chrome_ws_endpoint() or ""
        return f"http://127.0.0.1:{self._port()}"

    def connect(self, pw: Any) -> Any:
        """CDP로 붙는다. 붙은 브라우저의 다운로드 · 화면 설정은 건드리지 않는다(no_defaults)."""
        if not self.is_real_chrome_mode():
            return pw.chromium.connect_over_cdp(self.cdp_url, no_defaults=True)
        url = real_chrome_ws_endpoint()
        if not url:
            raise ProviderUnavailableError(REAL_CHROME_OFF_MSG)
        try:
            return pw.chromium.connect_over_cdp(url, no_defaults=True, timeout=REAL_CHROME_ALLOW_TIMEOUT_MS)
        except Exception as exc:
            raise ProviderUnavailableError(
                "사용 중인 Chrome에 연결하지 못했습니다. Chrome이 묻는 원격 디버깅 '허용'을 눌러 주세요 "
                f"(거부했거나 2분이 지났다면 다시 시도 · {type(exc).__name__})."
            ) from exc

    def active_engine_label(self) -> str:
        if self.is_real_chrome_mode():
            return "내 Google Chrome 그대로"
        if self.config.mode == ChromeMode.BUILTIN_CHROMIUM:
            return "Playwright 내장 Chromium"
        if self.config.mode == ChromeMode.ATTACH_PORT:
            return "외장 Chrome (디버깅 포트)"
        return "외장 Chrome (전용 프로필)"

    def is_builtin_mode(self) -> bool:
        return self.config.mode == ChromeMode.BUILTIN_CHROMIUM

    def is_real_chrome_mode(self) -> bool:
        return self.config.mode == ChromeMode.REAL_CHROME

    def profile_dir(self) -> Path:
        if self.config.profile_dir:
            p = Path(self.config.profile_dir).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
        if self.is_builtin_mode():
            return get_builtin_profile_dir()
        return get_default_chrome_profile_dir()

    def is_cdp_alive(self, timeout: float = 1.5) -> bool:
        if self.is_real_chrome_mode():
            return real_chrome_ws_endpoint() is not None
        try:
            resp = httpx.get(f"{self.cdp_url}/json/version", timeout=timeout)
            return resp.status_code == 200 and "webSocketDebuggerUrl" in resp.text
        except Exception:
            return False

    def is_browser_ready(self, check_cdp: bool = False) -> bool:
        if check_cdp and self.is_cdp_alive(timeout=0.35):
            return True
        if self.is_builtin_mode():
            return is_builtin_browser_installed()
        return detect_chrome_executable(self.config.executable_path) is not None

    def _resolve_launch_binary(self) -> Path:
        if self.is_builtin_mode():
            exe = get_builtin_chromium_executable(allow_playwright_probe=True)
            if not exe:
                raise ProviderUnavailableError(
                    "Playwright 내장 Chromium이 아직 설치되지 않았습니다. "
                    "설정 → 브라우저 탭에서 '내장 Chromium 설치' 버튼을 눌러 주세요."
                )
            return exe
        chrome_bin = detect_chrome_executable(self.config.executable_path)
        if not chrome_bin:
            raise ProviderUnavailableError(
                "외장 Google Chrome을 찾을 수 없습니다. Chrome을 설치하거나 내장 브라우저 모드를 선택하세요."
            )
        return chrome_bin

    def launch_chrome(
        self, start_url: str = "about:blank", headless: bool = False, cancel_event: threading.Event | None = None
    ) -> None:
        if self.is_cdp_alive():
            return
        if self.is_real_chrome_mode():
            # Chrome 136+는 기본 프로필에 --remote-debugging-port를 막으므로 사용자가 chrome://inspect에서 직접 켠다.
            # 명령줄의 chrome:// 주소는 Windows/Linux Chrome이 버리므로 macOS(open -a)에서만 대신 열어 준다
            if platform.system() == "Darwin":
                open_in_real_chrome(REMOTE_DEBUGGING_PAGE, custom_path=self.config.executable_path)
            deadline = time.monotonic() + self.config.timeout_seconds
            while time.monotonic() < deadline:
                _raise_if_cancelled(cancel_event)
                if self.is_cdp_alive():
                    return
                time.sleep(1.0)
            raise ProviderUnavailableError(REAL_CHROME_OFF_MSG)
        if self.config.mode == ChromeMode.ATTACH_PORT:
            raise ProviderUnavailableError(
                f"디버깅 포트({self.config.debug_port})에 실행 중인 Chrome이 없습니다. "
                "런처로 Chrome을 먼저 실행하거나 내장 브라우저 / 전용 프로필 모드를 사용하세요."
            )
        browser_bin = self._resolve_launch_binary()
        port = self._port()
        args = [
            str(browser_bin),
            f"--remote-debugging-port={port}",
            f"--user-data-dir={self.profile_dir()}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if headless:
            args.append("--headless=new")
        args.append(start_url)
        self._launch_port = port
        self._proc = subprocess.Popen(
            args,
            env=_playwright_env() if self.is_builtin_mode() else None,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=(platform.system() != "Windows"),
        )
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self.is_cdp_alive():
                return
            time.sleep(0.4)
        raise ProviderUnavailableError(
            f"브라우저 CDP 포트({self._port()}) 응답 대기 시간이 초과되었습니다."
        )

    def ensure_connected(self, start_url: str = "about:blank", cancel_event: threading.Event | None = None) -> None:
        if not self.is_cdp_alive():
            self.launch_chrome(start_url=start_url, headless=self.config.headless_for_web_ai, cancel_event=cancel_event)

    def open_in_real_chrome(self, url: str) -> bool:
        return open_in_real_chrome(url, custom_path=self.config.executable_path)

    def open_url(self, url: str) -> None:
        """선택된 브라우저(내장 Chromium / 외장 Chrome)를 열어 지정 URL을 사용자에게 표시한다."""
        if self.is_real_chrome_mode():
            self.open_in_real_chrome(url)  # 보여 주기만 하면 되므로 디버깅 연결 없이 새 탭
            return
        self.ensure_connected(start_url=url)
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                browser = self.connect(pw)
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                page.bring_to_front()
        except Exception:
            if not self.is_builtin_mode():
                import webbrowser

                webbrowser.open(url)

    def run_with_page(
        self, url: str, callback: Any, timeout_ms: int = 30_000, cancel_event: threading.Event | None = None
    ) -> Any:
        """내장/외장 브라우저에서 새 페이지를 열어 콜백을 실행하고 안전하게 정리한다."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ProviderUnavailableError(f"Playwright 패키지 로드 실패: {exc}") from exc

        # 이미 CDP가 열려 있으면 내장/외장 구분 없이 기존 세션에 붙어서 작업
        if self.is_cdp_alive():
            with sync_playwright() as pw:
                browser = self.connect(pw)
                _raise_if_cancelled(cancel_event)  # '허용'을 기다리는 사이 취소했으면 탭을 열지 않는다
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

        # 내장 모드: persistent_context로 직접 실행 (별도 포트 충돌 없음)
        if self.is_builtin_mode():
            exe = self._resolve_launch_binary()
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(get_builtin_browsers_dir())
            with sync_playwright() as pw:
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_dir()),
                    executable_path=str(exe),
                    headless=self.config.headless_for_web_ai,
                    args=["--no-first-run", "--no-default-browser-check"],
                )
                try:
                    page = context.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    return callback(page)
                finally:
                    try:
                        context.close()
                    except Exception:
                        pass

        # 외장 모드: 시스템 Chrome 실행 후 CDP attach
        self.ensure_connected(start_url="about:blank", cancel_event=cancel_event)
        with sync_playwright() as pw:
            browser = self.connect(pw)
            _raise_if_cancelled(cancel_event)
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
