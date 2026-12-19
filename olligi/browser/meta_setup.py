"""Meta for Developers 초기 설정, 토큰 갱신 및 실제 Google Chrome 토큰 자동 감지 보조."""

from __future__ import annotations

import platform
import re
import subprocess
import threading
import time
from typing import Any, Callable

from olligi.browser.chrome_manager import ChromeManager, read_clipboard_text
from olligi.browser.safety_guard import SafetyGuard, load_selectors
from olligi.providers.base import ProviderUnavailableError

_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_\-])((?:EA|IG)[A-Za-z0-9_\-+=/.|]{25,})")

_MAC_CHROME_EXPLORER_SCRIPT = r"""
if application "Google Chrome" is running then
    tell application "Google Chrome"
        repeat with w in windows
            repeat with t in tabs of w
                try
                    set u to URL of t
                    if u contains "developers.facebook.com" then
                        set v to execute t javascript "(function(){const out=[];document.querySelectorAll('input,textarea').forEach(el=>{if(el.value&&el.value.length>25)out.push(el.value);});return out.join('\n');})()"
                        if v is not missing value and v is not "" then return v
                    end if
                on error errMsg
                    return "__JS_ERR__:" & errMsg
                end try
            end repeat
        end repeat
    end tell
end if
return ""
"""


def _try_read_macos_chrome_explorer_token() -> tuple[str | None, bool]:
    """macOS 실행 중인 Google Chrome의 Meta 탭 입력란에서 토큰을 읽는다.

    반환: (감지된 토큰 또는 None, AppleScript JS 계속 시도 가능 여부)
    """
    if platform.system() != "Darwin":
        return None, False
    try:
        res = subprocess.run(
            ["osascript", "-e", _MAC_CHROME_EXPLORER_SCRIPT],
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        combined = f"{out}\n{err}"
        if (
            out.startswith("__JS_ERR__:")
            or "Apple Events" in combined
            or "turned off" in combined
            or "자바스크립트" in combined
            or "Not authorized" in combined
        ):
            return None, False
        m = _TOKEN_RE.search(out)
        if m:
            return m.group(1), True
        return None, True
    except Exception:
        return None, False


class MetaSetupAssistant:
    """실제 Google Chrome(로그인 유지) 또는 내장 브라우저로 Graph API Explorer 토큰을 자동 감지한다."""

    REQUIRED_SCOPES = (
        "instagram_basic",
        "instagram_content_publish",
        "pages_show_list",
        "pages_read_engagement",
    )

    def __init__(self, chrome: ChromeManager) -> None:
        self.chrome = chrome
        self.selectors = load_selectors().get("meta_developers", {})
        self.guard = SafetyGuard()

    def open_apps_console(self) -> None:
        url = self.selectors.get("apps_url", "https://developers.facebook.com/apps/")
        self.chrome.open_url(url)

    def open_graph_explorer(self) -> None:
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")
        self.chrome.open_url(url)

    @staticmethod
    def _scan_page_inputs(page: Any) -> str | None:
        try:
            values: list[str] = page.evaluate(
                """() => {
                    const out = [];
                    document.querySelectorAll('input, textarea').forEach(el => {
                        if (el.value && el.value.length > 25) out.push(el.value);
                    });
                    return out;
                }"""
            )
            for val in values:
                m = _TOKEN_RE.search(val)
                if m:
                    return m.group(1)
        except Exception:
            pass
        return None

    def capture_token_from_graph_explorer(
        self,
        timeout_seconds: int = 180,
        use_real_chrome: bool = True,
        cancel_event: threading.Event | None = None,
        status_callback: Callable[[str], None] | None = None,
        clipboard_reader: Callable[[], str] | None = None,
        poll_interval: float = 0.8,
    ) -> dict[str, str]:
        """Graph API Explorer에서 생성된 EA.../IG... 토큰을 실제 Google Chrome 또는 내장 브라우저에서 감지한다."""
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")
        clip_fn = clipboard_reader or read_clipboard_text
        baseline_clip = (clip_fn() or "").strip()

        def _check_clipboard() -> str | None:
            cur = (clip_fn() or "").strip()
            if cur and cur != baseline_clip:
                m = _TOKEN_RE.search(cur)
                if m:
                    return m.group(1)
            return None

        def _emit(msg: str) -> None:
            if status_callback:
                try:
                    status_callback(msg)
                except Exception:
                    pass

        if use_real_chrome:
            # 1) 실행 중인 Chrome이 디버깅 포트(CDP)로 열려 있다면 기존 탭 재사용/직접 DOM 감지
            if self.chrome.is_cdp_alive(timeout=0.5):
                from playwright.sync_api import sync_playwright

                _emit("연결된 Google Chrome(CDP)에서 Explorer 탭 확인 중…")
                with sync_playwright() as pw:
                    browser = pw.chromium.connect_over_cdp(self.chrome.cdp_url)
                    context = browser.contexts[0] if browser.contexts else browser.new_context()
                    page = None
                    for existing in context.pages:
                        if "developers.facebook.com/tools/explorer" in (existing.url or ""):
                            page = existing
                            break
                    if page is None:
                        page = context.new_page()
                        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                    try:
                        page.bring_to_front()
                    except Exception:
                        pass
                    _emit("Google Chrome에서 토큰 생성 후 자동 감지(또는 복사) 대기 중…")
                    deadline = time.monotonic() + timeout_seconds
                    while time.monotonic() < deadline:
                        if cancel_event and cancel_event.is_set():
                            raise ProviderUnavailableError("브라우저 토큰 감지가 취소되었습니다.")
                        tok = self._scan_page_inputs(page)
                        if tok:
                            return {"access_token": tok, "source": "chrome_cdp"}
                        clip_tok = _check_clipboard()
                        if clip_tok:
                            return {"access_token": clip_tok, "source": "chrome_clipboard"}
                        time.sleep(poll_interval)
                raise ProviderUnavailableError(
                    "Google Chrome에서 토큰을 감지하지 못했습니다. "
                    "토큰 생성 후 복사(Cmd+C / Ctrl+C)하거나 스마트 붙여넣기 탭을 이용해 주세요."
                )

            # 2) 일반 실행 중인 Google Chrome(로그인 유지)으로 바로 열기 + AppleScript DOM/클립보드 자동 감지
            self.chrome.open_in_real_chrome(url)
            _emit("실행 중인 Google Chrome에서 열었습니다 · 토큰 생성 후 자동 감지(또는 복사) 대기 중…")
            applescript_js_ok = platform.system() == "Darwin"
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                if cancel_event and cancel_event.is_set():
                    raise ProviderUnavailableError("브라우저 토큰 감지가 취소되었습니다.")
                if applescript_js_ok:
                    tok, applescript_js_ok = _try_read_macos_chrome_explorer_token()
                    if tok:
                        return {"access_token": tok, "source": "chrome_applescript"}
                clip_tok = _check_clipboard()
                if clip_tok:
                    return {"access_token": clip_tok, "source": "chrome_clipboard"}
                time.sleep(poll_interval)
            raise ProviderUnavailableError(
                "Google Chrome에서 토큰을 감지하지 못했습니다. "
                "토큰 생성 후 복사(Cmd+C / Ctrl+C)하거나 스마트 붙여넣기 탭을 이용해 주세요."
            )

        # 3) Playwright 내장 브라우저(별도 세션) 모드
        def _watch(page: Any) -> dict[str, str]:
            _emit("내장 브라우저에서 토큰 생성 후 자동 감지 대기 중…")
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                if cancel_event and cancel_event.is_set():
                    raise ProviderUnavailableError("브라우저 토큰 감지가 취소되었습니다.")
                tok = self._scan_page_inputs(page)
                if tok:
                    return {"access_token": tok, "source": "playwright_dom"}
                clip_tok = _check_clipboard()
                if clip_tok:
                    return {"access_token": clip_tok, "source": "playwright_clipboard"}
                time.sleep(poll_interval)
            raise ProviderUnavailableError(
                "Graph API Explorer에서 토큰을 감지하지 못했습니다. 생성 후 스마트 붙여넣기 탭에 복사해 주세요."
            )

        return self.chrome.run_with_page(url, _watch, timeout_ms=45_000)
