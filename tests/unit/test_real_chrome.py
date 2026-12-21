"""'내 Google Chrome 그대로' 모드: chrome://inspect 원격 디버깅으로 사용 중인 Chrome에 붙는지 검증."""

from __future__ import annotations

import socket
import threading

import playwright.sync_api
import pytest

from olligi.browser import chrome_manager as cm
from olligi.core.config import ChromeConfig
from olligi.core.models import ChromeMode

WS = "ws://127.0.0.1:9222/devtools/browser/x"
_REAL_ENDPOINT = cm.real_chrome_ws_endpoint  # conftest가 막기 전의 실제 함수


class _Page:
    def __init__(self) -> None:
        self.closed = False
        self.urls: list[str] = []

    def goto(self, url, **kw):
        self.urls.append(url)

    def close(self):
        self.closed = True


class _Ctx:
    def __init__(self) -> None:
        self.made: list[_Page] = []

    def new_page(self):
        self.made.append(_Page())
        return self.made[-1]


class _Browser:
    def __init__(self) -> None:
        self.contexts = [_Ctx()]
        self.closed = False

    def close(self):
        self.closed = True


class _PW:
    """sync_playwright() 대역: connect_over_cdp 호출 인자를 기록한다."""

    def __init__(self, browser=None, error: Exception | None = None) -> None:
        self.chromium = self
        self.browser = browser or _Browser()
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    def connect_over_cdp(self, url, **kw):
        self.calls.append((url, kw))
        if self.error:
            raise self.error
        return self.browser

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _real_mgr(monkeypatch, endpoint=WS, opened=None):
    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: endpoint)
    sink = opened if opened is not None else []
    monkeypatch.setattr(cm, "open_in_real_chrome", lambda url, custom_path="": sink.append(url) or True)
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)
    return cm.ChromeManager(ChromeConfig(mode=ChromeMode.REAL_CHROME))


def test_ws_endpoint_reads_devtools_active_port(tmp_path):
    assert _REAL_ENDPOINT(tmp_path) is None  # 원격 디버깅 꺼짐(파일 없음)

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    (tmp_path / "DevToolsActivePort").write_text(f"{port}\n/devtools/browser/abc-123\n")
    try:
        assert _REAL_ENDPOINT(tmp_path) == f"ws://127.0.0.1:{port}/devtools/browser/abc-123"
    finally:
        srv.close()
    assert _REAL_ENDPOINT(tmp_path) is None  # Chrome 종료 후 남은 파일은 무시

    (tmp_path / "DevToolsActivePort").write_text("garbage")
    assert _REAL_ENDPOINT(tmp_path) is None


def test_real_chrome_waits_for_user_then_connects_without_overrides(monkeypatch):
    opened: list[str] = []
    mgr = _real_mgr(monkeypatch, opened=opened)
    monkeypatch.setattr(cm.platform, "system", lambda: "Darwin")
    answers = iter([None, None, WS])  # 처음엔 꺼져 있다가 사용자가 켜면 주소가 생김
    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: next(answers, WS))

    assert mgr.active_engine_label() == "내 Google Chrome 그대로"
    mgr.launch_chrome()
    assert opened == [cm.REMOTE_DEBUGGING_PAGE]  # 꺼져 있으면 사용자의 Chrome에 켜는 화면을 연다

    pw = _PW()
    assert mgr.connect(pw) is pw.browser
    assert pw.calls == [(WS, {"no_defaults": True, "timeout": cm.REAL_CHROME_ALLOW_TIMEOUT_MS})]

    # 페이지를 보여 주기만 할 때는 디버깅 연결 없이 사용 중인 Chrome 새 탭
    monkeypatch.setattr(mgr, "ensure_connected", lambda **kw: pytest.fail("open_url은 CDP 연결이 필요 없음"))
    mgr.open_url("https://example.com/")
    assert opened[-1] == "https://example.com/"


def test_run_with_page_closes_only_its_own_tab(monkeypatch):
    mgr = _real_mgr(monkeypatch)
    pw = _PW()
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", lambda: pw)

    assert mgr.run_with_page("https://example.com/", lambda page: page.urls[-1]) == "https://example.com/"
    page = pw.browser.contexts[0].made[0]
    assert page.closed and not pw.browser.closed  # 사용자의 Chrome · 다른 탭은 그대로

    cancel = threading.Event()
    cancel.set()  # '허용'을 기다리는 사이 취소했다면 탭을 새로 열지 않는다
    with pytest.raises(cm.ProviderUnavailableError, match="취소"):
        mgr.run_with_page("https://example.com/", lambda page: None, cancel_event=cancel)
    assert len(pw.browser.contexts[0].made) == 1


def test_real_chrome_errors_are_korean_guidance(monkeypatch):
    clock = iter(range(0, 10_000, 50))
    mgr = _real_mgr(monkeypatch, endpoint=None)
    monkeypatch.setattr(cm.time, "monotonic", lambda: next(clock))
    with pytest.raises(cm.ProviderUnavailableError, match="chrome://inspect/#remote-debugging"):
        mgr.launch_chrome()
    with pytest.raises(cm.ProviderUnavailableError, match="원격 디버깅이 꺼져"):
        mgr.connect(_PW())

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(cm.ProviderUnavailableError, match="취소"):
        mgr.launch_chrome(cancel_event=cancel)

    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: WS)
    with pytest.raises(cm.ProviderUnavailableError, match="허용"):  # 거부 · 2분 초과 시 영어 Timeout 대신 안내
        mgr.connect(_PW(error=TimeoutError("Timeout 120000ms exceeded")))


def test_app_browser_avoids_port_used_by_real_chrome(monkeypatch):
    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: WS)  # 내 Chrome이 9222 사용 중
    builtin = cm.ChromeManager(ChromeConfig(mode=ChromeMode.BUILTIN_CHROMIUM, debug_port=9222))
    assert builtin.cdp_url == "http://127.0.0.1:9223"
    attach = cm.ChromeManager(ChromeConfig(mode=ChromeMode.ATTACH_PORT, debug_port=9222))
    assert attach.cdp_url == "http://127.0.0.1:9222"  # 사용자가 직접 고른 포트는 그대로
    assert cm.ChromeManager(ChromeConfig(debug_port=9222)).cdp_url == "http://127.0.0.1:9223"
    edge = cm.ChromeManager(ChromeConfig(debug_port=65535))
    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: "ws://127.0.0.1:65535/devtools/browser/x")
    assert edge.cdp_url == "http://127.0.0.1:65534"

    # 앱이 9223으로 띄운 브라우저가 살아 있으면, 사용자가 내 Chrome 디버깅을 꺼도 9223을 계속 쓴다
    class _Alive:
        def poll(self):
            return None

    builtin._proc, builtin._launch_port = _Alive(), 9223
    monkeypatch.setattr(cm, "real_chrome_ws_endpoint", lambda *a: None)
    assert builtin.cdp_url == "http://127.0.0.1:9223"
    builtin._proc = None
    assert builtin.cdp_url == "http://127.0.0.1:9222"


def test_wizard_login_uses_chosen_engine_but_guide_pages_use_users_chrome(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")
    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.wizard.setup_wizard import SetupWizard

    QApplication.instance() or QApplication([])
    ctx = AppContext()
    wiz = SetupWizard(ctx)
    engine: list[str] = []
    real: list[str] = []
    monkeypatch.setattr(ctx.chrome, "open_url", lambda url: engine.append(url))
    monkeypatch.setattr(ctx.chrome, "open_in_real_chrome", lambda url: real.append(url) or True)

    wiz.cb_mode.setCurrentIndex(wiz.cb_mode.findData(ChromeMode.DEDICATED_PROFILE.value))
    wiz._open_engine_login()  # Gemini 로그인은 웹 AI가 쓸 그 엔진 프로필에
    assert engine == ["https://gemini.google.com/app"] and ctx.config.chrome.mode == ChromeMode.DEDICATED_PROFILE
    wiz._safe_open("https://developers.facebook.com/apps/")  # 안내 페이지는 내 Chrome에
    assert real == ["https://developers.facebook.com/apps/"] and len(engine) == 1
    wiz.close()


def test_meta_pages_open_in_users_chrome(monkeypatch):
    from olligi.browser.gas_deploy import GasDeployAssistant
    from olligi.browser.meta_setup import MetaSetupAssistant

    opened: list[str] = []
    monkeypatch.setattr(cm, "open_in_real_chrome", lambda url, custom_path="": opened.append(url) or True)
    mgr = cm.ChromeManager(ChromeConfig(mode=ChromeMode.BUILTIN_CHROMIUM))
    monkeypatch.setattr(mgr, "ensure_connected", lambda **kw: pytest.fail("내장 브라우저를 띄우면 안 됨"))
    meta = MetaSetupAssistant(mgr)
    meta.open_apps_console()
    meta.open_graph_explorer()
    GasDeployAssistant(mgr).open_apps_script_home()
    assert [u.split("/")[2] for u in opened] == ["developers.facebook.com", "developers.facebook.com", "script.google.com"]
