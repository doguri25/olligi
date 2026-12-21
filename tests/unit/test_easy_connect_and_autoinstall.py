"""v1.5.0: 종료 시 자동 설치, Chrome 직접 조작 토큰 · API 수집, 간편 입력(클립보드 · 파일) 테스트."""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path

import pytest

from olligi.core.updater import build_install_script, schedule_install_on_exit

SECRET = "0123456789abcdef0123456789abcdef"
TOKEN = "EAABautoTOKEN4444444444444444444444444"
APP_ID = "1234567890123"


# ── 종료 시 자동 설치 ─────────────────────────────────────────────
def test_install_scripts_wait_for_exit_and_install_silently(tmp_path: Path):
    target = tmp_path / "올리기 도우미.app"
    ext, mac = build_install_script(tmp_path / "Olligi-macos-arm64.dmg", 4242, target, "Darwin", relaunch=True)
    assert ext == ".sh"
    assert "while kill -0 4242" in mac and "exit 1" in mac  # 종료 대기에 상한
    assert "hdiutil attach" in mac and "ditto" in mac
    assert 'rm -rf "$TARGET.new" "$TARGET.old"' in mac  # 이전 실패 잔여물 때문에 앱이 중첩 이동되지 않게
    assert 'mv "$TARGET.old" "$TARGET"' in mac  # 교체 실패 시 기존 앱 복구
    assert '[ "$OK" = 1 ] && open "$TARGET"' in mac  # 성공했을 때만 다시 열기
    _, mac_quit = build_install_script(tmp_path / "a.dmg", 4242, target, "Darwin", relaunch=False)
    assert 'open "$TARGET"' not in mac_quit  # 그냥 종료한 경우엔 다시 열지 않음

    ext, win = build_install_script(
        Path("C:\\Users\\it's \u2019q\\Olligi-Setup-win-x64.exe"), 4242, Path("C:\\앱\\olligi.exe"), "Windows", relaunch=True
    )
    assert ext == ".ps1"
    assert "Wait-Process -Id 4242" in win
    assert "'/VERYSILENT'" in win and "'/SUPPRESSMSGBOXES'" in win
    assert "it''s \u2019\u2019q" in win  # PowerShell 작은따옴표(유니코드 포함) 이스케이프
    assert "$p.ExitCode -eq 0" in win  # UAC 거부 · 설치 실패 시 재실행 안 함

    ext, deb = build_install_script(tmp_path / "olligi_1.5.0_amd64.deb", 4242, Path("/opt/olligi/olligi"), "Linux", relaunch=True)
    assert "pkexec apt-get install -y" in deb and "nohup /opt/olligi/olligi" in deb

    for name, body in (("mac.sh", mac), ("deb.sh", deb)):
        script = tmp_path / name
        script.write_text(body, encoding="utf-8")
        subprocess.run(["bash", "-n", str(script)], check=True)


@pytest.mark.parametrize("pkexec_code, launched", [(1, False), (0, True)])
def test_linux_install_script_relaunches_only_on_success(tmp_path: Path, pkexec_code: int, launched: bool):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "pkexec").write_text(f"#!/bin/bash\nexit {pkexec_code}\n", encoding="utf-8")
    marker = tmp_path / "launched"
    app = tmp_path / "olligi"
    app.write_text(f"#!/bin/bash\ntouch {marker}\n", encoding="utf-8")
    for f in (stubs / "pkexec", app):
        f.chmod(0o755)
    # 999999: 존재하지 않는 PID → 종료 대기 없이 바로 설치 단계로
    _, body = build_install_script(tmp_path / "olligi.deb", 999_999, app, "Linux", relaunch=True)
    script = tmp_path / "install.sh"
    script.write_text(body, encoding="utf-8")
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}
    res = subprocess.run(["bash", str(script)], env=env, timeout=20, check=False)
    for _ in range(40):  # nohup 백그라운드 실행이 끝날 때까지 잠깐 대기
        if marker.exists() or not launched:
            break
        time.sleep(0.05)
    assert res.returncode == (0 if launched else 1)
    assert marker.exists() is launched


def test_schedule_install_on_exit_spawns_detached_helper(tmp_path: Path, monkeypatch):
    dmg = tmp_path / "Olligi-macos-arm64.dmg"
    dmg.write_bytes(b"dmg")
    target = tmp_path / "Apps" / "올리기도우미.app"
    target.mkdir(parents=True)

    # 소스 실행(번들 아님)이면 자가 설치하지 않는다
    assert schedule_install_on_exit(dmg, pid=1, system="Darwin") is False

    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr("olligi.core.updater.subprocess.Popen", lambda args, **kw: calls.append((args, kw)))
    assert schedule_install_on_exit(dmg, pid=4242, system="Darwin", target=target) is True
    args, kw = calls[0]
    script = Path(args[1])
    assert args[0] == "/bin/bash" and script.exists()
    assert "while kill -0 4242" in script.read_text(encoding="utf-8")
    assert kw["start_new_session"] is True
    assert kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"

    # 설치 폴더에 쓰기 권한이 없으면 수동 설치로 넘긴다
    monkeypatch.setattr("olligi.core.updater.os.access", lambda *a, **kw: False)
    assert schedule_install_on_exit(dmg, pid=4242, system="Darwin", target=target) is False


def test_main_window_installs_pending_update_on_quit(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None

    installer = tmp_path / "Olligi-macos-arm64.dmg"
    installer.write_bytes(b"new")
    ctx = AppContext()
    ctx.config.updates.auto_check_on_startup = False
    ctx.config.updates.pending_installer_path = str(installer)
    ctx.config.updates.pending_version = "99.0.0"

    scheduled: list[Path] = []
    monkeypatch.setattr(
        "olligi.ui.main_window.schedule_install_on_exit", lambda p, relaunch=False: scheduled.append(p) or True
    )
    win = MainWindow(ctx)
    try:
        assert not win.btn_update_banner.isHidden()
        assert "종료 시 자동 설치" in win.btn_update_banner.text()
        win._install_pending_update_on_quit()
        assert scheduled == [installer]
        assert ctx.config.updates.install_attempted_version == "99.0.0"
        win.close()

        # 설치를 시도했는데 다음 실행에도 구버전 → 실패로 보고 대기 상태를 비움 (매 종료마다 반복 설치 방지)
        win2 = MainWindow(ctx)
        assert ctx.config.updates.pending_installer_path == ""
        assert installer.exists()  # 설치 프로그램이 아직 UAC 대기 중일 수 있어 파일은 남김
        win2._install_pending_update_on_quit()
        assert scheduled == [installer]  # 다시 시도하지 않음
        win2.close()

        # 이미 같은/더 높은 버전이 설치되어 있으면 시작 시 대기 설치 파일을 정리
        ctx.config.updates.pending_installer_path = str(installer)
        ctx.config.updates.pending_version = "1.0.0"
        win3 = MainWindow(ctx)
        assert ctx.config.updates.pending_installer_path == ""
        assert not installer.exists()
        win3.close()
    finally:
        if ctx._scheduler is not None:
            ctx._scheduler.stop()


# ── Chrome 직접 조작으로 App ID · App Secret · 토큰 수집 ─────────────────
class _FakeLocator:
    def __init__(self, page: _FakeMetaPage, kind: str, available: bool = True) -> None:
        self.page = page
        self.kind = kind
        self.available = available

    def count(self) -> int:
        return 1 if self.available else 0

    @property
    def first(self) -> _FakeLocator:
        return self

    def click(self, timeout: int = 0) -> None:
        self.page.clicked[self.kind] = self.page.ticks

    def fill(self, value: str, timeout: int = 0) -> None:
        self.page.filled.append(value)

    def press(self, key: str, timeout: int = 0) -> None:
        pass

    def inner_text(self, timeout: int = 0) -> str:
        return ""


class _FakeMetaPage:
    """로그인 리디렉션 → 앱 목록 → 앱 설정(Secret 표시) → Explorer(토큰 생성)를 흉내 낸다."""

    def __init__(self, logged_in: bool = False, apps: int = 1) -> None:
        self.apps = apps
        self.url = "about:blank"
        self.logged_in = logged_in
        self.visits: list[str] = []
        self.ticks = 0
        self.clicked: dict[str, int] = {}
        self.filled: list[str] = []

    def bring_to_front(self) -> None:
        pass

    def is_closed(self) -> bool:
        self.ticks += 1
        if not self.logged_in and self.ticks >= 2:  # 사용자가 로그인 완료 → facebook.com 첫 화면
            self.logged_in = True
            self.url = "https://www.facebook.com/"
        return False

    def goto(self, url: str, **kw) -> None:
        self.visits.append(url)
        self.url = url if self.logged_in else "https://www.facebook.com/login/?next=" + url

    def _after_click(self, kind: str) -> bool:
        return kind in self.clicked and self.ticks > self.clicked[kind]

    def evaluate(self, js: str):
        if "a[href" in js:
            if not self.url.rstrip("/").endswith("/apps"):
                return []
            links = [[f"https://developers.facebook.com/apps/{APP_ID}/dashboard/", "올리기 앱"], ["https://developers.facebook.com/docs/apps/", "문서"]]
            if self.apps > 1:
                links.append(["https://developers.facebook.com/apps/5555555555/dashboard/", "다른 앱"])
            return links
        values: list[str] = []
        if "/settings/basic" in self.url:
            values += [APP_ID, SECRET if self._after_click("secret") else "••••••••"]
        if "/tools/explorer/" in self.url and self._after_click("token"):
            values.append(TOKEN)
        return values

    def get_by_role(self, role: str, name: re.Pattern[str]) -> _FakeLocator:
        if role == "button" and name.search("Show") and "/settings/basic" in self.url:
            return _FakeLocator(self, "secret")
        if role == "button" and name.search("Generate Access Token") and "/tools/explorer/" in self.url:
            return _FakeLocator(self, "token")
        return _FakeLocator(self, "none", available=False)

    def get_by_placeholder(self, pattern: re.Pattern[str]) -> _FakeLocator:
        return _FakeLocator(self, "perm", available="/tools/explorer/" in self.url and bool(pattern.search("Add a Permission")))

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, "body")


class _FakeDriver:
    def __init__(self, page: _FakeMetaPage) -> None:
        self.page = page

    def is_real_chrome_mode(self) -> bool:
        return True

    def run_with_page(self, url, callback, timeout_ms=0, cancel_event=None):
        return callback(self.page)


def test_auto_collect_meta_credentials_drives_chrome(monkeypatch):
    from olligi.browser.chrome_manager import ChromeManager
    from olligi.browser.meta_setup import MetaSetupAssistant
    from olligi.core.config import ChromeConfig
    from olligi.core.models import ChromeMode
    from olligi.providers.base import ProviderUnavailableError

    assistant = MetaSetupAssistant(ChromeManager(ChromeConfig(headless_for_web_ai=True)))
    # 기본(내장) 설정이어도 자동 조작은 사용자가 쓰는 Google Chrome 그대로(기존 로그인) 실행
    auto = assistant._automation_chrome(use_builtin=False)
    assert auto.config.mode == ChromeMode.REAL_CHROME and auto.config.headless_for_web_ai is False
    assert assistant._automation_chrome(use_builtin=True).config.mode == ChromeMode.BUILTIN_CHROMIUM
    for mode in (ChromeMode.DEDICATED_PROFILE, ChromeMode.ATTACH_PORT):  # 설정과 무관하게 '내 Chrome 그대로'
        other = MetaSetupAssistant(ChromeManager(ChromeConfig(mode=mode)))
        assert other._automation_chrome(use_builtin=False).config.mode == ChromeMode.REAL_CHROME

    page = _FakeMetaPage(logged_in=False)
    monkeypatch.setattr(assistant, "_automation_chrome", lambda use_builtin: _FakeDriver(page))
    statuses: list[str] = []
    res = assistant.auto_collect_meta_credentials(
        api_version="v21.0",
        status_callback=statuses.append,
        clipboard_reader=lambda: "",
        poll_interval=0,
        timeout_seconds=10,
    )
    assert res == {"access_token": TOKEN, "app_id": APP_ID, "app_secret": SECRET, "source": "chrome_automation"}
    assert any("로그인" in s for s in statuses)
    assert f"https://developers.facebook.com/apps/{APP_ID}/settings/basic/" in page.visits
    assert any(f"/tools/explorer/{APP_ID}/" in v and "version=v21.0" in v for v in page.visits)
    assert page.filled == list(MetaSetupAssistant.REQUIRED_SCOPES)

    # 이미 아는 App ID · Secret은 건너뛰고 바로 Explorer로 이동
    page2 = _FakeMetaPage(logged_in=True)
    monkeypatch.setattr(assistant, "_automation_chrome", lambda use_builtin: _FakeDriver(page2))
    res2 = assistant.auto_collect_meta_credentials(
        known_app_id="999999999", known_app_secret="sec", clipboard_reader=lambda: "", poll_interval=0, timeout_seconds=10
    )
    assert res2["app_id"] == "999999999" and res2["app_secret"] == "sec" and res2["access_token"] == TOKEN
    assert len(page2.visits) == 1 and "/tools/explorer/999999999/" in page2.visits[0]

    # 앱이 여러 개면 임의로 고르지 않고 App ID 입력을 요청
    monkeypatch.setattr(assistant, "_automation_chrome", lambda use_builtin: _FakeDriver(_FakeMetaPage(logged_in=True, apps=2)))
    with pytest.raises(ProviderUnavailableError, match=r"여러 개.*올리기 앱\(1234567890123\).*다른 앱\(5555555555\)"):
        assistant.auto_collect_meta_credentials(clipboard_reader=lambda: "", poll_interval=0, timeout_seconds=10)

    # 취소하면 즉시 중단
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr(assistant, "_automation_chrome", lambda use_builtin: _FakeDriver(_FakeMetaPage(logged_in=False)))
    with pytest.raises(ProviderUnavailableError, match="취소"):
        assistant.auto_collect_meta_credentials(cancel_event=cancel, clipboard_reader=lambda: "", poll_interval=0)


# ── 간편 입력 UI (클립보드 · 파일 · Chrome 탭) ───────────────────────────
def test_easy_credential_inputs_in_settings_and_connect_dialog(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.views.settings_view import SettingsView
    from olligi.ui.wizard.account_connect_dialog import CAPTURE_AUTO_CHROME, AccountConnectDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None
    monkeypatch.setattr("olligi.ui.views.settings_view.QMessageBox.information", lambda *a, **kw: None)

    blob = f"APP_ID={APP_ID}\nAPP_SECRET={SECRET}\nACCESS_TOKEN={TOKEN}\nIG_USER_ID=17841400000000000"
    ctx = AppContext()
    view = SettingsView(ctx)
    QApplication.clipboard().setText(blob)
    view._fill_meta_from_clipboard()
    assert view.ed_meta_token.text() == TOKEN
    assert view.ed_meta_app_id.text() == APP_ID
    assert view.ed_meta_secret.text() == SECRET
    assert view.ed_meta_ig_id.text() == "17841400000000000"

    # 기본 탭은 Chrome 자동 가져오기, 클립보드 붙여넣기 버튼은 토큰이 있으면 바로 조회
    dlg = AccountConnectDialog(ctx)
    assert "Chrome" in dlg.tabs.tabText(0)
    assert dlg.cb_capture_browser.itemData(0) == CAPTURE_AUTO_CHROME
    lookups: list[str] = []
    monkeypatch.setattr(dlg, "_start_smart_lookup", lambda: lookups.append(dlg.ed_blob.toPlainText()))
    dlg._paste_from_clipboard()
    assert lookups and TOKEN in lookups[0]
    lookups.clear()

    # CP949 .env 파일 불러오기 → 바로 자동 조회 시작
    env_file = tmp_path / "meta.env"
    env_file.write_bytes(f"# 메타 앱\nACCESS_TOKEN={TOKEN}\n".encode("cp949"))
    dlg.load_credentials_file(env_file)
    assert lookups and TOKEN in lookups[0] and "메타 앱" in lookups[0]

    # Chrome 자동 가져오기 결과로 App ID · Secret 칸 자동 채움
    dlg._on_creds_collected({"app_id": APP_ID, "app_secret": SECRET, "access_token": TOKEN})
    assert dlg.ed_oauth_app_id.text() == APP_ID and dlg.ed_oauth_secret.text() == SECRET
    assert dlg.ed_chrome_app_id.text() == APP_ID
    dlg.close()
    QApplication.clipboard().clear()
