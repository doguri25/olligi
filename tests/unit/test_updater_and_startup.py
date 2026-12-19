"""자동 업데이트, 버전/제작자 표기, 지연 뷰 생성 및 시작 속도 최적화 테스트."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import respx

from olligi.core.updater import (
    UpdateInfo,
    check_for_updates,
    download_update_asset,
    is_newer_version,
    parse_semver,
    select_platform_asset,
)
from olligi.storage.secrets import SecretStore
from olligi.version import APP_AUTHOR_CREDIT, APP_VERSION


def test_semver_and_platform_asset_selection():
    assert parse_semver("v1.4.0") == (1, 4, 0)
    assert is_newer_version("v1.4.1", "1.4.0")
    assert is_newer_version("2.0.0", "1.9.9")
    assert not is_newer_version("1.4.0", "1.4.0")
    assert not is_newer_version("1.3.9", "1.4.0")

    assets = [
        {"name": "Olligi-macos-arm64.dmg", "browser_download_url": "https://ex/a.dmg", "size": 100},
        {"name": "Olligi-Setup-win-x64.exe", "browser_download_url": "https://ex/a.exe", "size": 200},
        {"name": "olligi_1.5.0_amd64.deb", "browser_download_url": "https://ex/a.deb", "size": 300},
    ]
    assert select_platform_asset(assets, system="Darwin")["name"] == "Olligi-macos-arm64.dmg"  # type: ignore[index]
    assert select_platform_asset(assets, system="Windows")["name"] == "Olligi-Setup-win-x64.exe"  # type: ignore[index]
    assert select_platform_asset(assets, system="Linux")["name"] == "olligi_1.5.0_amd64.deb"  # type: ignore[index]


@respx.mock
def test_check_for_updates_and_streaming_download(tmp_path: Path):
    respx.get("https://api.github.com/repos/doguri25/olligi/releases/latest").mock(
        return_value=httpx.Response(
            200,
            json={
                "tag_name": "v9.9.9",
                "html_url": "https://github.com/doguri25/olligi/releases/tag/v9.9.9",
                "body": "새로운 기능이 추가되었습니다.",
                "published_at": "2026-12-20T00:00:00Z",
                "assets": [
                    {
                        "name": "Olligi-macos-arm64.dmg",
                        "browser_download_url": "https://dl.example.com/Olligi-macos-arm64.dmg",
                        "size": 12,
                    },
                    {
                        "name": "Olligi-Setup-win-x64.exe",
                        "browser_download_url": "https://dl.example.com/Olligi-Setup-win-x64.exe",
                        "size": 12,
                    },
                    {
                        "name": "olligi_9.9.9_amd64.deb",
                        "browser_download_url": "https://dl.example.com/olligi_9.9.9_amd64.deb",
                        "size": 12,
                    },
                ],
            },
        )
    )
    info = check_for_updates(current_version=APP_VERSION)
    assert info.has_update is True
    assert info.latest_version == "9.9.9"
    assert info.asset_name

    # 스트리밍 다운로드 + 진행률 콜백 + 원자적 .part 교체 검증
    payload = b"hello-update"
    respx.get(info.download_url).mock(
        return_value=httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})
    )
    progress_calls: list[tuple[int, int]] = []
    out = download_update_asset(
        info,
        dest_dir=tmp_path,
        progress_cb=lambda r, t: progress_calls.append((r, t)),
    )
    assert out.exists()
    assert out.read_bytes() == payload
    assert not (tmp_path / f"{info.asset_name}.part").exists()
    assert progress_calls and progress_calls[-1][0] == len(payload)


def test_secret_store_cache_avoids_repeated_backend_calls(monkeypatch):
    calls = 0

    class _FakeKeyring:
        @staticmethod
        def get_password(service, key):
            nonlocal calls
            calls += 1
            return "cached-token"

        @staticmethod
        def set_password(service, key, val):
            return None

        @staticmethod
        def delete_password(service, key):
            return None

    monkeypatch.setitem(__import__("sys").modules, "keyring", _FakeKeyring)
    store = SecretStore(use_memory=False)
    assert store.get("k1") == "cached-token"
    assert store.get("k1") == "cached-token"
    assert store.get("k1") == "cached-token"
    assert calls == 1


def test_lazy_views_version_author_and_update_dialog(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow
    from olligi.ui.wizard.update_dialog import UpdateDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    ctx = AppContext()
    ctx.config.updates.auto_check_on_startup = False
    win = MainWindow(ctx)
    try:
        # 시작 직후에는 대시보드만 생성되고 나머지 5개 뷰는 지연 상태
        assert win._compose_view is None
        assert win._queue_view is None
        assert win._studio_view is None
        assert win._logs_view is None
        assert win._settings_view is None

        # 사이드바 푸터에 버전 및 제작자 표기 확인
        assert f"v{APP_VERSION}" in win.lbl_footer_ver.text()
        assert win.lbl_footer_author.text() == APP_AUTHOR_CREDIT
        assert "raccoon@ai.cne.go.kr" in win.lbl_footer_author.text()

        # 프로퍼티 접근 시 즉시 지연 생성
        _ = win.compose_view
        assert win._compose_view is not None
        _ = win.settings_view
        assert win._settings_view is not None

        # 업데이트 다이얼로그 렌더링 검증
        dlg = UpdateDialog(
            UpdateInfo(
                current_version=APP_VERSION,
                latest_version="1.5.0",
                has_update=True,
                release_url="https://github.com/doguri25/olligi/releases/tag/v1.5.0",
                release_notes="테스트 릴리즈 노트",
                asset_name="Olligi-macos-arm64.dmg",
                download_url="https://dl.example.com/Olligi-macos-arm64.dmg",
                asset_size=150 * 1024 * 1024,
            ),
            parent=win,
        )
        assert dlg.btn_download.isEnabled()
        dlg.close()
        win.close()
    finally:
        if ctx._scheduler is not None:
            ctx._scheduler.stop()


def test_issuance_links_and_shortcut_buttons(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication, QPushButton

    from olligi.app_context import AppContext
    from olligi.core.links import (
        ALL_ISSUANCE_URLS,
        CLAUDE_API_KEY_URL,
        CLOUDFLARE_R2_URL,
        GAS_HOME_URL,
        GEMINI_API_KEY_URL,
        GOOGLE_CLOUD_OAUTH_URL,
        GOOGLE_DRIVE_URL,
        META_APPS_CONSOLE_URL,
        META_GRAPH_EXPLORER_URL,
        META_TOKEN_DEBUGGER_URL,
    )
    from olligi.ui.views.settings_view import SettingsView
    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog
    from olligi.ui.wizard.setup_wizard import SetupWizard

    assert ALL_ISSUANCE_URLS
    for name, url in ALL_ISSUANCE_URLS.items():
        assert url.startswith("https://"), f"{name} must start with https://"

    app = QApplication.instance() or QApplication([])
    assert app is not None

    ctx = AppContext()
    settings = SettingsView(ctx)
    settings_urls = {btn.property("link_url") for btn in settings.findChildren(QPushButton) if btn.property("link_url")}
    for expected in (
        GEMINI_API_KEY_URL,
        CLAUDE_API_KEY_URL,
        GOOGLE_DRIVE_URL,
        GOOGLE_CLOUD_OAUTH_URL,
        META_GRAPH_EXPLORER_URL,
        META_TOKEN_DEBUGGER_URL,
        META_APPS_CONSOLE_URL,
        GAS_HOME_URL,
        CLOUDFLARE_R2_URL,
    ):
        assert expected in settings_urls

    wizard = SetupWizard(ctx)
    wizard_urls = {btn.property("link_url") for btn in wizard.findChildren(QPushButton) if btn.property("link_url")}
    for expected in (
        META_GRAPH_EXPLORER_URL,
        META_TOKEN_DEBUGGER_URL,
        GOOGLE_DRIVE_URL,
        GOOGLE_CLOUD_OAUTH_URL,
        GEMINI_API_KEY_URL,
        CLAUDE_API_KEY_URL,
    ):
        assert expected in wizard_urls

    dlg = AccountConnectDialog(ctx)
    dlg_urls = {btn.property("link_url") for btn in dlg.findChildren(QPushButton) if btn.property("link_url")}
    for expected in (
        META_GRAPH_EXPLORER_URL,
        META_TOKEN_DEBUGGER_URL,
        META_APPS_CONSOLE_URL,
    ):
        assert expected in dlg_urls

    settings.close()
    wizard.close()
    dlg.close()
