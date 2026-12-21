"""Meta for Developers 초기 설정, 토큰 갱신 및 실제 Google Chrome 토큰 자동 감지 보조."""

from __future__ import annotations

import platform
import re
import subprocess
import threading
import time
from typing import Any, Callable
from urllib.parse import quote, urlparse

from olligi.browser.chrome_manager import ChromeManager, read_clipboard_text
from olligi.browser.safety_guard import SafetyGuard, load_selectors
from olligi.core.models import ChromeMode
from olligi.providers.base import ProviderUnavailableError

_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_\-])((?:EA|IG)[A-Za-z0-9_\-+=/.|]{25,})")
_APP_ID_RE = re.compile(r"/apps/(\d{6,20})(?=[/?#]|$)")
_APP_SECRET_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
_SHOW_SECRET_RE = re.compile(r"^\s*(show|표시|보기)\s*$", re.IGNORECASE)
_GENERATE_TOKEN_RE = re.compile(r"generate access token|액세스 토큰 생성|access token 생성|토큰 생성", re.IGNORECASE)
_ADD_PERMISSION_RE = re.compile(r"add a permission|권한 추가", re.IGNORECASE)
_DEV_HOST = "developers.facebook.com"
_LOGIN_URL_HINTS = ("/login", "login.php", "/checkpoint", "two_step", "two_factor", "/recover")


def _is_developer_page(url: str) -> bool:
    low = (url or "").lower()
    return urlparse(low).netloc == _DEV_HOST and not any(h in low for h in _LOGIN_URL_HINTS)


def _is_facebook_home(url: str) -> bool:
    """로그인 직후 도착하는 facebook.com 첫 화면 (다시 개발자 페이지로 보내도 안전한 곳)."""
    parsed = urlparse((url or "").lower())
    return parsed.netloc.endswith("facebook.com") and parsed.netloc != _DEV_HOST and parsed.path in ("", "/", "/home.php")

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
        self.chrome.open_in_real_chrome(url)

    def open_graph_explorer(self) -> None:
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")
        self.chrome.open_in_real_chrome(url)

    # ── Chrome 직접 조작: App ID · App Secret · 액세스 토큰 한 번에 가져오기 ──────────────
    def _automation_chrome(self, use_builtin: bool) -> ChromeManager:
        """자동 조작용 브라우저: 기본은 사용자가 쓰는 Google Chrome 그대로(기존 로그인), 창은 항상 보이게."""
        cfg = self.chrome.config.model_copy(update={"headless_for_web_ai": False})
        if use_builtin:
            cfg.mode = ChromeMode.BUILTIN_CHROMIUM
        else:
            cfg.mode = ChromeMode.REAL_CHROME
        return ChromeManager(cfg)

    @staticmethod
    def _scan_apps(page: Any) -> dict[str, str]:
        """개발자 앱 목록 링크에서 {App ID: 앱 이름}을 읽는다."""
        try:
            links: list[list[str]] = page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href*=\"/apps/\"]'),"
                " a => [a.href, (a.innerText || '').trim().split('\\n')[0]])"
            )
        except Exception:
            links = []
        found: dict[str, str] = {}
        for href, name in links:
            m = _APP_ID_RE.search(href or "")
            if m and (m.group(1) not in found or not found[m.group(1)]):
                found[m.group(1)] = name or ""
        return found

    @staticmethod
    def _scan_app_secret(page: Any) -> str | None:
        try:
            values: list[str] = page.evaluate(
                "() => Array.from(document.querySelectorAll('input:not([type=password])'), el => el.value || '')"
            )
        except Exception:
            values = []
        for val in values:
            if _APP_SECRET_RE.fullmatch(val.strip()):
                return val.strip()
        try:
            text = page.locator("body").inner_text(timeout=1500) or ""
        except Exception:
            text = ""
        hits = set(_APP_SECRET_RE.findall(text))
        return hits.pop() if len(hits) == 1 else None  # 후보가 여러 개면 잘못 고를 수 있어 포기

    @staticmethod
    def _has_button(page: Any, name_re: re.Pattern[str]) -> bool:
        try:
            return page.get_by_role("button", name=name_re).count() > 0
        except Exception:
            return False

    @staticmethod
    def _click_first(page: Any, name_re: re.Pattern[str]) -> bool:
        for role in ("button", "link"):
            try:
                loc = page.get_by_role(role, name=name_re)
                if loc.count() > 0:
                    loc.first.click(timeout=3000)
                    return True
            except Exception:
                continue
        return False

    def _try_add_permissions(self, page: Any) -> bool:
        try:
            box = page.get_by_placeholder(_ADD_PERMISSION_RE)
            if box.count() == 0:
                return False
            field = box.first
            for scope in self.REQUIRED_SCOPES:
                field.click(timeout=2000)
                field.fill(scope, timeout=2000)
                field.press("Enter", timeout=2000)
            return True
        except Exception:
            return False

    def auto_collect_meta_credentials(
        self,
        use_builtin: bool = False,
        known_app_id: str = "",
        known_app_secret: str = "",
        api_version: str = "v21.0",
        timeout_seconds: int = 300,
        secret_wait_seconds: int = 90,
        token_grace_seconds: int = 45,
        render_wait_seconds: int = 20,
        cancel_event: threading.Event | None = None,
        status_callback: Callable[[str], None] | None = None,
        clipboard_reader: Callable[[], str] | None = None,
        poll_interval: float = 0.8,
    ) -> dict[str, str]:
        """Chrome을 직접 조작해 Meta App ID · App Secret · 액세스 토큰을 한 번에 가져온다.

        로그인 · 2단계 인증 · 비밀번호 재확인 · 권한 승인 팝업은 우회하지 않고
        사용자가 Chrome 창에서 직접 처리하는 동안 기다린다. 단계(로그인/앱/Secret/토큰)마다 timeout_seconds를 새로 준다.
        """
        clip_fn = clipboard_reader or read_clipboard_text
        baseline_clip = (clip_fn() or "").strip()
        deadline = time.monotonic() + timeout_seconds

        def _new_phase() -> None:
            nonlocal deadline
            deadline = time.monotonic() + timeout_seconds

        def _emit(msg: str) -> None:
            if status_callback:
                try:
                    status_callback(msg)
                except Exception:
                    pass

        def _tick(page: Any) -> None:
            if cancel_event and cancel_event.is_set():
                raise ProviderUnavailableError("Chrome 자동 가져오기가 취소되었습니다.")
            if page.is_closed():
                raise ProviderUnavailableError("Chrome 탭이 닫혀 자동 가져오기를 중단했습니다.")
            if time.monotonic() > deadline:
                raise ProviderUnavailableError(
                    "Chrome 자동 가져오기 시간이 초과되었습니다. 토큰을 복사해 '붙여넣기 · 파일' 탭을 이용해 주세요."
                )
            time.sleep(poll_interval)

        def _wait_for(page: Any, probe: Callable[[], Any], seconds: float) -> Any:
            """React 화면이 그려질 때까지 probe가 값을 줄 때까지 기다린다 (없으면 None)."""
            until = time.monotonic() + seconds
            while True:
                found = probe()
                if found or time.monotonic() > until:
                    return found
                _tick(page)

        def _open(page: Any, url: str) -> None:
            _new_phase()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            except Exception:
                pass  # 로그인 리디렉션 · 느린 로딩은 아래에서 다시 확인
            while not _is_developer_page(page.url or ""):
                if _is_facebook_home(page.url or ""):
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                    except Exception:
                        pass
                else:
                    _emit("Chrome 창에서 Facebook 로그인(또는 보안 확인)을 마쳐 주세요 · 끝나면 자동으로 이어집니다")
                _tick(page)
            _new_phase()

        def _drive(page: Any) -> dict[str, str]:
            try:
                page.bring_to_front()
            except Exception:
                pass

            # 1) App ID
            app_id = known_app_id.strip()
            if not app_id:
                _emit("Meta 앱 목록에서 App ID를 찾는 중…")
                _open(page, self.selectors.get("apps_url", "https://developers.facebook.com/apps/"))
                apps = _wait_for(page, lambda: self._scan_apps(page), 60) or {}
                if not apps:
                    raise ProviderUnavailableError(
                        "Meta 개발자 앱을 찾지 못했습니다. 앱 콘솔에서 앱(비즈니스 유형)을 먼저 만든 뒤 다시 시도해 주세요."
                    )
                if len(apps) > 1:
                    listing = ", ".join(f"{name or '이름 없음'}({aid})" for aid, name in apps.items())
                    raise ProviderUnavailableError(
                        f"Meta 앱이 여러 개입니다: {listing}\n'App ID' 칸에 사용할 앱의 ID를 넣고 다시 눌러 주세요."
                    )
                app_id = next(iter(apps))

            # 2) App Secret (선택 · 60일 장기 토큰 변환용, 비밀번호 재확인은 사용자가 직접)
            app_secret = known_app_secret.strip()
            if not app_secret:
                _emit(f"App ID {app_id} 확인 · App Secret 읽는 중…")
                _open(page, f"https://developers.facebook.com/apps/{app_id}/settings/basic/")
                _wait_for(page, lambda: self._has_button(page, _SHOW_SECRET_RE) or self._scan_app_secret(page), render_wait_seconds)
                _emit("App Secret '표시'에서 비밀번호를 입력하면 자동으로 읽습니다 (건너뛰어도 토큰은 가져옵니다)")
                shown = False

                def _probe_secret() -> str | None:
                    nonlocal shown
                    if not shown:
                        shown = self._click_first(page, _SHOW_SECRET_RE)
                    return self._scan_app_secret(page)

                app_secret = _wait_for(page, _probe_secret, secret_wait_seconds) or ""

            # 3) Graph API Explorer에서 권한 추가 → 토큰 생성
            explorer = (
                f"https://developers.facebook.com/tools/explorer/{app_id}/"
                f"?method=GET&path={quote('me/accounts', safe='')}&version={api_version}"
            )
            _emit("Graph API Explorer에서 액세스 토큰 생성 중…")
            _open(page, explorer)
            _wait_for(page, lambda: self._has_button(page, _GENERATE_TOKEN_RE), render_wait_seconds)
            baseline_tok = self._scan_page_inputs(page)  # 화면이 그려진 뒤 읽어야 미리 채워진 예전 토큰을 새 토큰으로 착각하지 않음
            if not self._try_add_permissions(page):
                _emit("권한에 " + ", ".join(self.REQUIRED_SCOPES) + " 를 추가한 뒤 'Generate Access Token'을 눌러 주세요")
            clicked = False
            grace_until = time.monotonic() + token_grace_seconds
            while True:
                if not clicked and self._click_first(page, _GENERATE_TOKEN_RE):
                    clicked = True
                    _emit("열린 팝업에서 '계속'을 눌러 권한을 승인해 주세요 · 토큰이 생기면 자동으로 가져옵니다")
                tok = self._scan_page_inputs(page)
                if tok and tok != baseline_tok:
                    break
                cur_clip = (clip_fn() or "").strip()
                if cur_clip and cur_clip != baseline_clip:
                    m = _TOKEN_RE.search(cur_clip)
                    if m:
                        tok = m.group(1)
                        break
                if baseline_tok and time.monotonic() > grace_until:
                    tok = baseline_tok  # 이미 발급된 토큰이 그대로면 그 토큰을 사용 (권한 부족은 조회 단계에서 안내)
                    break
                _tick(page)
            return {"access_token": tok, "app_id": app_id, "app_secret": app_secret, "source": "chrome_automation"}

        driver = self._automation_chrome(use_builtin)
        if driver.is_real_chrome_mode():
            _emit(
                "사용 중인 Chrome에 연결 중… Chrome이 묻는 '허용'을 눌러 주세요 "
                "(원격 디버깅이 꺼져 있으면 주소창에 chrome://inspect/#remote-debugging 입력 후 켜기)"
            )
        return driver.run_with_page("about:blank", _drive, timeout_ms=45_000, cancel_event=cancel_event)

    @staticmethod
    def _scan_page_inputs(page: Any) -> str | None:
        try:
            values: list[str] = page.evaluate(
                """() => {
                    const out = [];
                    document.querySelectorAll('input:not([type=password]), textarea').forEach(el => {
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
                    browser = self.chrome.connect(pw)
                    if cancel_event and cancel_event.is_set():
                        raise ProviderUnavailableError("브라우저 토큰 감지가 취소되었습니다.")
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
