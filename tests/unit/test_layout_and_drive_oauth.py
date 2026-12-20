"""v1.5.1: 가로 스크롤 · 눌림 없는 레이아웃, 미리보기 동기화, Google Drive OAuth 연결."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from olligi.providers.drive_client import find_client_secret_json, parse_client_config

_INSTALLED = {"installed": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "sec", "redirect_uris": ["http://localhost"]}}


@pytest.fixture()
def ui(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")
    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow
    from olligi.ui.styles import get_stylesheet

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(get_stylesheet("light"))
    ctx = AppContext()
    win = MainWindow(ctx)
    yield app, ctx, win
    win.close()


def _settle(app) -> None:
    for _ in range(5):
        app.processEvents()


def test_flow_layout_wraps_instead_of_widening(ui):
    from PySide6.QtWidgets import QPushButton, QWidget

    from olligi.ui.widgets.flow_layout import FlowLayout

    box = QWidget()
    flow = FlowLayout(box, spacing=8)
    for i in range(5):
        b = QPushButton(f"b{i}")
        b.setFixedSize(100, 30)
        flow.addWidget(b)
    assert flow.minimumSize().width() == 100  # 가장 넓은 한 개만큼만 요구
    assert flow.heightForWidth(1000) == 30
    assert flow.heightForWidth(220) == 30 * 3 + 8 * 2  # 두 개씩 3줄


def test_compose_preview_follows_media_removal(ui, tmp_path: Path):
    _app, _ctx, win = ui
    cv = win.compose_view
    paths = []
    for i, color in enumerate(((99, 102, 241), (236, 72, 153))):
        p = tmp_path / f"p{i}.jpg"
        Image.new("RGB", (400, 500), color).save(p)
        paths.append(p)
    cv.add_media_files(paths)
    assert cv.lbl_insta_meta.text() == "CAROUSEL · 2장"

    cv.drop_list.setCurrentRow(0)
    cv._remove_selected()
    assert cv.lbl_insta_meta.text() == "IMAGE · 1장"

    cv.drop_list.setCurrentRow(0)
    cv._remove_selected()
    assert cv.lbl_insta_meta.text() == "미리보기"
    assert cv.preview_img.pixmap().isNull()
    assert "미리보기" in cv.preview_img.text()


def test_min_window_has_no_horizontal_scroll_or_squeezed_fields(ui, tmp_path: Path):
    from PySide6.QtWidgets import (
        QAbstractScrollArea,
        QLineEdit,
        QPushButton,
        QTabWidget,
    )

    app, _ctx, win = ui
    cv = win.compose_view
    p = tmp_path / "a.jpg"
    Image.new("RGB", (400, 500), (1, 2, 3)).save(p)
    cv.add_media_files([p])
    cv.ed_title.setText("레이아웃 테스트")
    assert cv.create_post_record(publish_now=False) is not None
    cv.refresh()

    win._navigate_to(1)
    win.show()
    win.resize(win.minimumSizeHint())
    _settle(app)
    scrolled = [s for s in cv.findChildren(QAbstractScrollArea) if s.isVisible() and s.horizontalScrollBar().isVisible()]
    assert scrolled == []
    btn = next(b for b in cv.findChildren(QPushButton) if b.text() == "선택 건 지금 게시")
    table_bottom = cv.table.mapTo(cv, cv.table.rect().bottomLeft()).y()
    assert table_bottom < btn.mapTo(cv, btn.rect().topLeft()).y()

    win._navigate_to(5)
    sv = win.settings_view
    tabs = sv.findChild(QTabWidget)
    for i in range(tabs.count()):
        tabs.setCurrentIndex(i)
        _settle(app)
        squeezed = [
            e.placeholderText() or e.text()
            for e in tabs.widget(i).findChildren(QLineEdit)
            if e.isVisible() and e.height() < e.sizeHint().height() - 2
        ]
        assert squeezed == [], (tabs.tabText(i), squeezed)
    assert sv.acc_table.height() >= 200


def test_drive_client_json_helpers(tmp_path: Path):
    assert parse_client_config(json.dumps(_INSTALLED))
    assert parse_client_config(json.dumps({"web": _INSTALLED["installed"]})) is None
    assert parse_client_config("not json") is None

    d1, d2 = tmp_path / "Downloads", tmp_path / "Desktop"
    d1.mkdir()
    d2.mkdir()
    (d1 / "client_secret_web.json").write_text(json.dumps({"web": _INSTALLED["installed"]}))
    old = d1 / "client_secret_old.json"
    old.write_text(json.dumps(_INSTALLED))
    new = d2 / "client_secret_new.json"
    new.write_text(json.dumps(_INSTALLED))
    os.utime(old, (time.time() - 100, time.time() - 100))
    assert find_client_secret_json([d1, d2]) == new
    assert find_client_secret_json([tmp_path / "missing"]) is None


def test_settings_connect_and_disconnect_drive(ui, tmp_path: Path, monkeypatch):
    from olligi.providers.drive_client import GoogleDriveClient
    from olligi.storage.secrets import GOOGLE_OAUTH_CLIENT_JSON, GOOGLE_OAUTH_TOKEN_JSON
    from olligi.ui.views import settings_view as sv_mod

    app, ctx, win = ui
    client = tmp_path / "client_secret_x.json"
    client.write_text(json.dumps(_INSTALLED))
    monkeypatch.setattr(sv_mod, "find_client_secret_json", lambda: client)
    seen: dict = {}

    def fake_login(self, client_config_json: str, timeout_seconds=None) -> str:
        seen["client"] = client_config_json
        return json.dumps({"token": "t", "refresh_token": "r"})

    monkeypatch.setattr(GoogleDriveClient, "run_oauth_login", fake_login)
    sv = win.settings_view
    assert sv.lbl_drive_status.text() == "미연결"
    assert sv.connect_drive() is True
    assert not sv.btn_drive_connect.isEnabled() and not sv.btn_drive_pick.isEnabled()
    assert sv.connect_drive() is False  # 대기 중 중복 시작 방지
    sv._drive_thread.join(5)
    _settle(app)

    assert json.loads(seen["client"]) == _INSTALLED
    assert json.loads(ctx.secrets.get(GOOGLE_OAUTH_CLIENT_JSON)) == _INSTALLED
    assert json.loads(ctx.secrets.get(GOOGLE_OAUTH_TOKEN_JSON))["refresh_token"] == "r"
    assert ctx.drive_client.is_configured()
    assert sv.lbl_drive_status.text() == "연결됨"
    assert sv.btn_drive_connect.isEnabled() and sv.btn_drive_pick.isEnabled()

    sv.disconnect_drive()
    assert not ctx.secrets.has(GOOGLE_OAUTH_TOKEN_JSON)
    assert not ctx.drive_client.is_configured()
    assert sv.lbl_drive_status.text() == "미연결"


def test_settings_connect_drive_without_json_shows_guidance(ui, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from olligi.ui.views import settings_view as sv_mod

    _app, _ctx, win = ui
    monkeypatch.setattr(sv_mod, "find_client_secret_json", lambda: None)
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[1]))
    assert win.settings_view.connect_drive() is False
    assert shown == ["OAuth 클라이언트 JSON 필요"]


def test_settings_drive_oauth_failure_shows_korean_message(ui, tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from olligi.providers.drive_client import GoogleDriveClient
    from olligi.storage.secrets import GOOGLE_OAUTH_TOKEN_JSON
    from olligi.ui.views import settings_view as sv_mod

    app, ctx, win = ui
    client = tmp_path / "client_secret_x.json"
    client.write_text("\ufeff" + json.dumps(_INSTALLED), encoding="utf-8")  # BOM 포함 파일도 읽힘
    monkeypatch.setattr(sv_mod, "find_client_secret_json", lambda: client)

    def timeout_login(self, client_config_json: str, timeout_seconds=None) -> str:
        from google_auth_oauthlib.flow import WSGITimeoutError

        raise WSGITimeoutError("Timed out waiting for response from authorization server")

    monkeypatch.setattr(GoogleDriveClient, "run_oauth_login", timeout_login)
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    sv = win.settings_view
    assert sv.connect_drive() is True
    sv._drive_thread.join(5)
    _settle(app)
    assert shown and shown[0].startswith("5분 안에")
    assert not ctx.secrets.has(GOOGLE_OAUTH_TOKEN_JSON)
    assert sv.btn_drive_connect.isEnabled() and sv.lbl_drive_status.text() == "미연결"


def test_long_dynamic_text_does_not_widen_compose_panes(ui, tmp_path: Path):
    _app, _ctx, win = ui
    cv = win.compose_view
    left0 = cv.left_scroll.widget().minimumSizeHint().width()
    right0 = cv.right_scroll.widget().minimumSizeHint().width()
    video = tmp_path / ("KakaoTalk_Video_2026-12-19-12-34-56_final_edit_v2_" + "x" * 40 + ".mp4")
    video.write_bytes(b"0")
    cv.add_media_files([video])
    cv.lbl_tpl.setText("very_long_template_file_name_" + "y" * 60 + ".png")
    assert cv.lbl_insta_meta.toolTip() == video.name
    assert cv.left_scroll.widget().minimumSizeHint().width() <= left0
    assert cv.right_scroll.widget().minimumSizeHint().width() <= right0
