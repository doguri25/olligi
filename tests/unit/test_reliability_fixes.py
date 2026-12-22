"""중복 게시 · 멈춘 예약 · 계정 섞임 · 토큰 자동 갱신 회귀 테스트."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx
from PIL import Image

from olligi.core.config import TOKEN_NEVER_EXPIRES, AccountProfile, AppConfig, load_config, save_config
from olligi.core.models import DirectPostStatus, DriveFile, DriveFolder, JobStatus, MediaType, PublishResult
from olligi.core.pipeline import PublishPipeline
from olligi.core.state_machine import KEY_IG_MEDIA_ID, KEY_OWNER, KEY_RETRY_COUNT, KEY_STATUS, FolderStateMachine
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.providers.base import (
    PUBLISH_UNKNOWN,
    PUBLISH_UNKNOWN_MESSAGE,
    OlligiError,
    TokenExpiredError,
    UserActionRequiredError,
)
from olligi.scheduler.cron_manager import CronManager
from olligi.storage.database import Database
from olligi.storage.repositories import DirectPostRepository, JobRepository, LogRepository
from olligi.storage.secrets import META_APP_ID, META_LONG_LIVED_TOKEN, redact_text

IG_TOKEN = "IGAA" + "x" * 40


class _Drive:
    """폴더 1개짜리 Drive. fail_after_publish=True면 게시 완료 기록만 실패한다."""

    def __init__(self, img: Path, props: dict[str, str] | None = None) -> None:
        self.img = img
        self.folder = DriveFolder(id="f1", name="첫 게시물", created_time="2026-12-19", app_properties=dict(props or {}))
        self.fail_after_publish = False

    def is_configured(self) -> bool:
        return True

    def find_or_create_folder(self, name, parent_id=None):
        return DriveFolder(id=f"id_{name}", name=name)

    def list_child_folders(self, parent_id):
        return [DriveFolder(self.folder.id, self.folder.name, self.folder.created_time, "", dict(self.folder.app_properties))]

    def list_files(self, parent_id):
        if parent_id != "f1":
            return []
        return [DriveFile("i1", "01.jpg", "image/jpeg"), DriveFile("t1", "caption.txt", "text/plain")]

    def download_file(self, file_id, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.img.read_bytes() if file_id == "i1" else "캡션".encode())
        return dest

    def upload_file(self, local_path, parent_id, remote_name=None, mime_type=None):
        return DriveFile("up", str(remote_name), "image/jpeg")

    def update_app_properties(self, file_id, props):
        if self.fail_after_publish and props.get(KEY_IG_MEDIA_ID):
            raise ConnectionError("network down")
        self.folder.app_properties.update(props)
        return self.folder.app_properties

    def rename_file(self, file_id, new_name):
        self.folder.name = new_name
        return new_name


class _Host:
    def publish_temp(self, path, mime_type="image/jpeg"):
        return f"https://cdn.example.com/{path.name}", path.name

    def cleanup(self, handle):
        pass


class _Meta:
    def __init__(self) -> None:
        self.calls = 0

    def publish_single_image(self, url, caption):
        self.calls += 1
        return PublishResult(ig_media_id="IG_1", media_type=MediaType.IMAGE)


@pytest.fixture()
def img(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")
    p = tmp_path / "raw.jpg"
    Image.new("RGB", (800, 1000), (120, 80, 190)).save(p)
    return p


def _pipeline(tmp_path: Path, drive, meta) -> PublishPipeline:
    db = Database(tmp_path / "t.db")
    return PublishPipeline(
        config=AppConfig(),
        drive_client=drive,
        ai_orchestrator=AIOrchestrator({}, {}, [], []),
        meta_client_factory=lambda *_: meta,
        job_repo=JobRepository(db),
        log_repo=LogRepository(db),
        media_host_factory=lambda _: _Host(),
        direct_post_repo=DirectPostRepository(db),
    )


def test_drive_failure_after_publish_never_posts_twice(img, tmp_path):
    drive, meta = _Drive(img), _Meta()
    drive.fail_after_publish = True
    pipe = _pipeline(tmp_path, drive, meta)
    assert pipe.run_scheduled_slot()[0].status == JobStatus.COMPLETED

    drive.fail_after_publish = False
    assert pipe.run_scheduled_slot() == []  # 다시 올리지 않고 Drive 기록 · 이름만 복구
    assert meta.calls == 1
    assert drive.folder.name == "첫 게시물_완료"
    assert drive.folder.app_properties[KEY_IG_MEDIA_ID] == "IG_1"


@pytest.mark.parametrize(
    "props", [{KEY_STATUS: "PAUSED"}, {KEY_STATUS: "FAILED", KEY_RETRY_COUNT: "3"}]
)
def test_manual_publish_resumes_blocked_folder(img, tmp_path, props):
    drive, meta = _Drive(img, props), _Meta()
    pipe = _pipeline(tmp_path, drive, meta)
    assert pipe.run_scheduled_slot() == []  # 자동 실행은 계속 건너뜀
    rep = pipe.publish_folder("f1")
    assert rep is not None and rep.status == JobStatus.COMPLETED and meta.calls == 1
    assert pipe.publish_folder("f1") is None and meta.calls == 1


@respx.mock
def test_lost_publish_response_is_not_treated_as_failure():
    from olligi.providers.meta_graph import MetaGraphClient

    base = "https://graph.facebook.com/v21.0"
    respx.post(f"{base}/1/media").mock(return_value=httpx.Response(200, json={"id": "c1"}))
    respx.get(f"{base}/c1").mock(
        side_effect=[httpx.Response(200, json={"status_code": s}) for s in ("FINISHED", "PUBLISHED")]
    )
    respx.post(f"{base}/1/media_publish").mock(side_effect=httpx.ReadTimeout("lost"))
    client = MetaGraphClient("EAAx", "1", sleep_fn=lambda _: None, max_retries=1)
    assert client.publish_single_image("https://cdn.example.com/1.jpg", "c").ig_media_id == "c1"


def test_numbered_completed_folder_is_not_renamed_again():
    sm = FolderStateMachine()
    assert sm.is_completed_name("여행_완료_2") and not sm.is_completed_name("여행_완료_예정")


def test_direct_post_error_before_upload_is_marked_failed(img, tmp_path):
    pipe = _pipeline(tmp_path, None, _Meta())
    pid = pipe.direct_post_repo.create(title="t", caption_text="", media_paths=[str(img)])  # 캡션 없음 + AI 없음
    assert pipe.publish_direct_post(pid).status == JobStatus.FAILED
    row = pipe.direct_post_repo.get(pid)
    assert row["status"] == DirectPostStatus.FAILED.value and row["last_error"]


def test_startup_marks_missed_and_interrupted_direct_posts(img):
    from olligi.app_context import AppContext

    ctx = AppContext()
    now = datetime.now(timezone.utc)
    missed = ctx.direct_repo.create("a", "", ["x"], scheduled_at=(now - timedelta(hours=3)).isoformat())
    recent = ctx.direct_repo.create("b", "", ["x"], scheduled_at=(now - timedelta(minutes=5)).isoformat())
    stuck = ctx.direct_repo.create("c", "", ["x"], status="PUBLISHING")
    ctx.recover_direct_posts()
    assert [ctx.direct_repo.get(i)["status"] for i in (missed, recent, stuck)] == ["FAILED", "SCHEDULED", "FAILED"]


def test_no_active_days_means_no_publish_but_token_check_stays():
    cfg = AppConfig().schedule
    cfg.active_days = []
    cm = CronManager(cfg, on_publish_slot=lambda _: None, on_token_check=lambda: None)
    cm.reload(cfg)
    assert [j.id for j in cm._scheduler.get_jobs()] == ["daily_token_check"]
    cfg.enabled = False
    cm.reload(cfg)
    assert [j.id for j in cm._scheduler.get_jobs()] == ["daily_token_check"]


def test_pipeline_uses_each_accounts_own_folder_and_watermark(img):
    from olligi.app_context import AppContext

    ctx = AppContext()
    ctx.config.drive.queue_folder_id = "SHARED"
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb", queue_folder_name="B전용", watermark_text="@bbb"))
    ctx.config.upsert_account(AccountProfile(id="c", username="ccc", watermark_text="@ccc"))
    b = ctx.build_pipeline("b").config
    assert (b.drive.queue_folder_name, b.drive.queue_folder_id, b.template.watermark_text) == ("B전용", "", "@bbb")
    c = ctx.build_pipeline("c").config
    assert (c.drive.queue_folder_id, c.template.watermark_text) == ("SHARED", "@ccc")

    pid = ctx.direct_repo.create("t", "", ["x"], account_id="b")
    assert ctx.build_direct_pipeline(pid).config.template.watermark_text == "@bbb"


def test_manual_token_goes_to_active_account(img):
    from olligi.app_context import AppContext

    ctx = AppContext()
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb", token_expires_at="2020-01-01T00:00:00+00:00"))
    ctx.secrets.set_account_secret("b", "meta_token", "old")
    ctx.save_meta_credentials(token="new", ig_user_id="178")
    creds = ctx.get_account_meta_credentials("b")
    assert (creds["access_token"], creds["ig_user_id"]) == ("new", "178")
    assert ctx.config.get_account("b").token_expires_at == ""
    assert ctx.get_account_meta_credentials("default")["access_token"] == ""


@respx.mock
def test_instagram_token_is_renewed_without_app_secret(img):
    from olligi.app_context import AppContext

    route = respx.get("https://graph.instagram.com/refresh_access_token").mock(
        return_value=httpx.Response(200, json={"access_token": IG_TOKEN + "new", "expires_in": 5184000})
    )
    ctx = AppContext()
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb"))
    ctx.secrets.set_account_secret("b", "meta_token", IG_TOKEN)
    ctx.check_tokens()
    assert route.calls[0].request.url.params["grant_type"] == "ig_refresh_token"
    assert ctx.get_account_meta_credentials("b")["access_token"] == IG_TOKEN + "new"
    assert ctx.token_days_left(ctx.config.get_account("b")) in (59, 60)
    ctx.check_tokens()
    assert route.call_count == 1  # 넉넉히 남았으면 다시 부르지 않음


@respx.mock
def test_failed_renewal_keeps_old_token_and_warns(img):
    from olligi.app_context import AppContext

    respx.get("https://graph.instagram.com/refresh_access_token").mock(
        return_value=httpx.Response(400, json={"error": {"code": 100, "message": "too new"}})
    )
    ctx = AppContext()
    soon = (datetime.now(timezone.utc) + timedelta(days=3, hours=1)).isoformat()
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb", token_expires_at=soon))
    ctx.secrets.set_account_secret("b", "meta_token", IG_TOKEN)
    ctx.check_tokens()
    assert ctx.get_account_meta_credentials("b")["access_token"] == IG_TOKEN
    assert any("D-3" in e["message"] for e in ctx.log_repo.list_logs(stage="TOKEN"))


@pytest.mark.parametrize("can_publish", [True, False])
@respx.mock
def test_page_token_is_used_only_when_it_can_publish(can_publish):
    from olligi.providers.meta_oauth import resolve_meta_accounts_from_token

    base = "https://graph.facebook.com/v21.0"
    respx.get(f"{base}/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": "EAAlong", "expires_in": 5184000})
    )
    page = {"id": "p", "name": "P", "access_token": "EAApage", "instagram_business_account": {"id": "17", "username": "u"}}
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": [page]}))
    respx.get(f"{base}/17/content_publishing_limit").mock(
        return_value=httpx.Response(200, json={"data": []})
        if can_publish
        else httpx.Response(400, json={"error": {"code": 10, "message": "no permission"}})
    )
    acc = resolve_meta_accounts_from_token("EAAshort", app_id="1", app_secret="s")["accounts"][0]
    if can_publish:
        assert (acc["access_token"], acc["expires_at"]) == ("EAApage", TOKEN_NEVER_EXPIRES)
    else:
        assert acc["access_token"] == "EAAlong" and acc["expires_at"].startswith("20")


def test_expired_drive_login_asks_to_reconnect(monkeypatch):
    import json

    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials

    from olligi.providers.base import ProviderUnavailableError
    from olligi.providers.drive_client import GoogleDriveClient

    def boom(self, request):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(Credentials, "refresh", boom)
    cl = GoogleDriveClient(
        token_json=json.dumps(
            {"token": "t", "refresh_token": "r", "client_id": "c", "client_secret": "s", "expiry": "2020-01-01T00:00:00Z"}
        )
    )
    with pytest.raises(ProviderUnavailableError, match="다시 연결"):
        cl.list_child_folders("x")
    assert cl.auth_failed


def test_instagram_tokens_are_masked_in_logs():
    assert IG_TOKEN not in redact_text(f"token {IG_TOKEN} end")
    assert "EAAB_cd-" not in redact_text("EAAB_cd-" + "Z" * 30)


# ── UI ──────────────────────────────────────────────────────────


@pytest.fixture()
def ui(img, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow
    from olligi.ui.styles import get_stylesheet

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(get_stylesheet("light"))
    shown: list[str] = []
    for kind in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, kind, lambda *a, **k: shown.append(a[1]))
    ctx = AppContext()
    win = MainWindow(ctx)
    yield app, ctx, win, shown
    win.close()


def test_queue_refresh_keeps_the_selected_folder(ui):
    _app, ctx, win, _ = ui
    for i in ("a", "b"):
        ctx.job_repo.upsert_job(i, i, i, "PENDING", caption_text=f"캡션 {i}")
    qv = win.queue_view
    qv.refresh()
    row = next(r for r, j in enumerate(qv._jobs) if j["drive_folder_id"] == "a")
    qv.table.selectRow(row)
    qv.caption_edit.setPlainText("직접 고친 캡션")
    ctx.job_repo.upsert_job("a", "a", "a", "PENDING")  # 갱신되면 목록 순서가 바뀐다
    qv.refresh()
    sent: list = []
    qv.publish_folder_requested.connect(lambda *a: sent.append(a))
    qv._emit_action(dry_run=True)
    assert sent == [("a", True, "직접 고친 캡션")]


def test_settings_save_keeps_sidebar_theme_and_switched_account(ui):
    _app, ctx, win, _ = ui
    sv = win.settings_view
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb", watermark_text="@bbb"), set_active=False)
    win._toggle_theme()
    ctx.set_active_account("b")
    win._refresh_all()
    sv.apply_to_config()
    assert ctx.config.ui.theme == "dark"
    assert ctx.config.instagram.target_username == "bbb"
    sv.ed_watermark.setText("@새워터마크")
    sv.apply_to_config()
    assert ctx.build_pipeline().config.template.watermark_text == "@새워터마크"


def test_compose_rejects_past_time_and_disabled_reels(ui, img, tmp_path):
    from PySide6.QtCore import QDate

    _app, ctx, win, shown = ui
    cv = win.compose_view
    cv.add_media_files([img])
    cv.date_edit.setDate(QDate(2020, 1, 1))
    cv._submit(publish_now=False)
    cv.clear_media()
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0")
    cv.add_media_files([video])
    cv._submit(publish_now=True)
    assert shown == ["지난 시각", "릴스 꺼짐"]
    assert ctx.direct_repo.list_posts() == []


def test_compose_survives_broken_image_and_html_caption(ui, tmp_path):
    _app, _ctx, win, _ = ui
    cv = win.compose_view
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    cv.add_media_files([bad])
    assert "미리보기" in cv.preview_img.text()
    cv.ed_caption.setPlainText("I <3 you\n둘째 줄")
    assert "&lt;3" in cv.lbl_preview_cap.text() and "<br>" in cv.lbl_preview_cap.text()


def test_publish_now_is_not_picked_up_by_scheduler(ui, img):
    _app, ctx, win, _ = ui
    win.compose_view.add_media_files([img])
    pid = win.compose_view.create_post_record(publish_now=True)
    assert ctx.direct_repo.get(pid)["status"] == "DRAFT" and ctx.direct_repo.list_scheduled() == []


def test_connect_dialog_picks_up_copied_instagram_token(ui, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

    _app, ctx, win, shown = ui
    opened: list[str] = []
    monkeypatch.setattr(ctx.chrome, "open_in_real_chrome", lambda url: bool(opened.append(url)) or True)
    dlg = AccountConnectDialog(ctx, parent=win)
    lookups: list[str] = []
    monkeypatch.setattr(dlg, "_start_smart_lookup", lambda: lookups.append(dlg.ed_blob.toPlainText()))
    QApplication.clipboard().setText(IG_TOKEN + "old")
    dlg._start_instagram_connect()
    assert opened and lookups == []  # 누르기 전부터 있던 토큰은 무시
    QApplication.clipboard().setText("EA 앱 만들기")
    assert lookups == []  # 토큰이 아닌 글을 복사하면 계속 기다림
    QApplication.clipboard().setText(IG_TOKEN)
    assert lookups == [IG_TOKEN]
    QApplication.clipboard().setText(IG_TOKEN + "x")
    assert lookups == [IG_TOKEN]  # 찾은 뒤에는 클립보드를 더 보지 않음

    dlg._cancel_flow()
    dlg._on_error("취소됨")
    assert shown == []  # 직접 취소했을 때는 오류 창을 띄우지 않음


def test_apply_accounts_stores_per_account_token(ui):
    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

    _app, ctx, win, _ = ui
    dlg = AccountConnectDialog(ctx, parent=win)
    dlg.apply_discovered_accounts(
        {
            "access_token": "USER",
            "expires_at": "2027-01-01T00:00:00+00:00",
            "accounts": [
                {"username": "a", "ig_user_id": "1", "access_token": "PAGE", "expires_at": TOKEN_NEVER_EXPIRES},
                {"username": "b", "ig_user_id": "2"},
            ],
        }
    )
    assert ctx.get_account_meta_credentials("ig_a")["access_token"] == "PAGE"
    assert ctx.config.get_account("ig_a").token_expires_at == TOKEN_NEVER_EXPIRES
    assert ctx.get_account_meta_credentials("ig_b")["access_token"] == "USER"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_window_fits_small_laptop_screen(ui, theme):
    from olligi.ui.styles import get_stylesheet

    app, _ctx, win, _ = ui
    app.setStyleSheet(get_stylesheet(theme))
    win.show()
    for i in range(6):
        win._navigate_to(i)
        app.processEvents()
    assert win.minimumSizeHint().height() <= 700
    assert win.minimumSizeHint().width() <= 1100


# ── 리뷰에서 찾은 중복 게시 · 덮어쓰기 ─────────────────────────


class _LostMeta(_Meta):
    """게시는 됐지만 결과를 확인하지 못한 경우."""

    def publish_single_image(self, url, caption):
        self.calls += 1
        raise UserActionRequiredError(PUBLISH_UNKNOWN_MESSAGE, reason=PUBLISH_UNKNOWN)


@respx.mock
def test_unknown_publish_result_asks_user_instead_of_failing():
    from olligi.providers.meta_graph import MetaGraphClient

    base = "https://graph.facebook.com/v21.0"
    respx.post(f"{base}/1/media").mock(return_value=httpx.Response(200, json={"id": "c1"}))
    respx.get(f"{base}/c1").mock(
        side_effect=[httpx.Response(200, json={"status_code": "FINISHED"}), httpx.ConnectError("down")]
    )
    respx.post(f"{base}/1/media_publish").mock(side_effect=httpx.ReadTimeout("lost"))
    client = MetaGraphClient("EAAx", "1", sleep_fn=lambda _: None, max_retries=1)
    with pytest.raises(UserActionRequiredError) as err:
        client.publish_single_image("https://cdn.example.com/1.jpg", "c")
    assert err.value.reason == PUBLISH_UNKNOWN


def test_unknown_publish_result_is_not_posted_again_automatically(img, tmp_path):
    drive, meta = _Drive(img), _LostMeta()
    save = drive.update_app_properties

    def offline_after_publish(file_id, props):
        if meta.calls == 1 and props.get(KEY_STATUS) == "PAUSED" and not drive.back_online:
            raise ConnectionError("network down")
        return save(file_id, props)

    drive.back_online = False
    drive.update_app_properties = offline_after_publish
    pipe = _pipeline(tmp_path, drive, meta)
    with pytest.raises(UserActionRequiredError):
        pipe.run_scheduled_slot()
    assert drive.folder.app_properties[KEY_STATUS] == "PUBLISHING"  # Drive에도 적지 못한 상태

    drive.back_online = True
    assert pipe.run_scheduled_slot() == [] and meta.calls == 1
    assert drive.folder.app_properties[KEY_STATUS] == "PAUSED"
    assert pipe.job_repo.get_by_folder_id("f1")["last_error_message"] == PUBLISH_UNKNOWN_MESSAGE


@pytest.mark.parametrize("owner", ["desktop", "gas"])
def test_folder_left_publishing_waits_for_the_user(img, tmp_path, owner):
    drive, meta = _Drive(img, {KEY_STATUS: "PUBLISHING", KEY_OWNER: owner}), _Meta()
    pipe = _pipeline(tmp_path, drive, meta)
    with pytest.raises(UserActionRequiredError):  # 목록에 아직 '준비 중'으로 보일 때 눌러도 바로 올리지 않는다
        pipe.publish_folder("f1")
    assert pipe.run_scheduled_slot() == [] and meta.calls == 0
    assert pipe.publish_folder("f1", confirmed=True).status == JobStatus.COMPLETED and meta.calls == 1


def test_manual_publish_checks_local_record_first(img, tmp_path):
    drive, meta = _Drive(img), _Meta()
    drive.fail_after_publish = True
    pipe = _pipeline(tmp_path, drive, meta)
    pipe.run_scheduled_slot()
    pipe.publish_folder("f1")  # Drive 기록은 계속 실패하는 중
    assert meta.calls == 1


def test_local_db_error_after_publish_is_not_a_failure(img, tmp_path):
    drive, meta = _Drive(img), _Meta()
    pipe = _pipeline(tmp_path, drive, meta)
    save = pipe.job_repo.upsert_job

    def locked(**kw):
        if kw.get("ig_media_id"):
            raise sqlite3.OperationalError("database is locked")
        return save(**kw)

    pipe.job_repo.upsert_job = locked
    assert pipe.run_scheduled_slot()[0].status == JobStatus.COMPLETED
    pipe.job_repo.upsert_job = save
    assert drive.folder.name == "첫 게시물_완료" and pipe.run_scheduled_slot() == [] and meta.calls == 1


def test_drive_property_limit_does_not_block_the_queue(img, tmp_path):
    """Drive appProperties는 키와 값을 합쳐 UTF-8 124바이트까지만 받는다."""

    class Broken(_Meta):
        def publish_single_image(self, url, caption):
            raise OlligiError("미디어를 가져오지 못했습니다. " * 10)

    drive = _Drive(img)
    save = drive.update_app_properties

    def strict(file_id, props):
        for k, v in props.items():
            assert len((k + v).encode()) <= 124, k
        return save(file_id, props)

    drive.update_app_properties = strict
    drive.upload_file = lambda *a, **k: DriveFile("x" * 33, "up", "image/jpeg")
    pipe = _pipeline(tmp_path, drive, Broken())
    for _ in range(3):
        assert pipe.run_scheduled_slot()[0].status == JobStatus.FAILED
    assert drive.folder.app_properties[KEY_RETRY_COUNT] == "3" and pipe.run_scheduled_slot() == []


def test_batch_rereads_folder_before_each_post(img, tmp_path):
    drive, meta = _Drive(img), _Meta()
    pipe = _pipeline(tmp_path, drive, meta)
    scan = pipe.scan_queue

    def scan_then_gas_posts():
        found = scan()
        drive.folder.app_properties[KEY_IG_MEDIA_ID] = "BY_GAS"
        return found

    pipe.scan_queue = scan_then_gas_posts
    pipe.run_scheduled_slot()
    assert meta.calls == 0


def test_timer_skips_direct_post_that_is_no_longer_scheduled(img, tmp_path):
    meta = _Meta()
    pipe = _pipeline(tmp_path, None, meta)
    pid = pipe.direct_post_repo.create(title="t", caption_text="글", media_paths=[str(img)], status="FAILED")
    pipe.publish_direct_post(pid, expected_status="SCHEDULED")
    assert meta.calls == 0
    assert pipe.publish_direct_post(pid).status == JobStatus.COMPLETED and meta.calls == 1


@respx.mock
@pytest.mark.parametrize("change", ["reconnect", "paste", "delete"])
def test_renewal_never_overwrites_a_newer_token(img, change):
    from olligi.app_context import AppContext

    ctx = AppContext()
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb", ig_user_id="2"))
    ctx.secrets.set_account_secret("b", "meta_token", IG_TOKEN)

    def user_acts_meanwhile(request):
        if change == "delete":
            ctx.delete_account("b")
        elif change == "paste":
            ctx.save_meta_credentials(token="NEW", account_id="b")
        else:
            ctx.config.upsert_account(AccountProfile(id="b", username="bbb", ig_user_id="2"))
            ctx.secrets.set_account_secret("b", "meta_token", "NEW")
        return httpx.Response(200, json={"access_token": "RENEWED_OLD", "expires_in": 5184000})

    respx.get("https://graph.instagram.com/refresh_access_token").mock(side_effect=user_acts_meanwhile)
    ctx.check_tokens()
    assert ctx.secrets.get_account_secret("b", "meta_token") == (None if change == "delete" else "NEW")


def test_deleting_legacy_default_account_removes_its_global_token(img):
    from olligi.app_context import AppContext

    ctx = AppContext()
    ctx.secrets.set(META_LONG_LIVED_TOKEN, "LEGACY")
    ctx.config.upsert_account(AccountProfile(id="b", username="bbb"))
    ctx.delete_account("default")
    assert ctx.get_account_meta_credentials("default")["access_token"] == ""


def test_old_config_moves_shared_name_and_watermark_to_accounts(tmp_path):
    old = {
        "active_account_id": "default",
        "accounts": [{"id": "default", "username": "eueuruaa"}],
        "instagram": {"target_username": "my_shop"},
        "template": {"watermark_text": "@brand"},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    cfg = load_config(path)
    assert (cfg.accounts[0].username, cfg.accounts[0].watermark_text) == ("my_shop", "@brand")

    for old_version in ({"version": "1.2"}, {"accounts": []}):  # 1.1 이하는 계정 목록 자체가 없었다
        path.write_text(json.dumps({**old, **old_version}), encoding="utf-8")
        assert load_config(path).accounts[0].watermark_text == "@brand"

    old["template"] = {}  # 초기값 @eueuruaa는 물려받지 않는다
    path.write_text(json.dumps(old), encoding="utf-8")
    cfg = load_config(path)
    assert cfg.accounts[0].watermark_text == "@my_shop"

    cfg.accounts[0].watermark_text = ""  # 지운 뒤 다시 켜도 되살아나지 않는다
    save_config(cfg, path)
    assert load_config(path).accounts[0].watermark_text == ""


def test_long_pause_marks_missed_direct_post(img):
    from olligi.app_context import AppContext

    ctx = AppContext()
    late = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    pid = ctx.direct_repo.create("a", "", ["x"], scheduled_at=late)
    ctx.sync_direct_schedules()
    assert ctx.direct_repo.get(pid)["status"] == "FAILED"


def test_connecting_an_account_drops_stale_typed_token(ui):
    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

    _app, ctx, win, _ = ui
    ctx.secrets.set(META_APP_ID, "APP_A")
    ctx.config.upsert_account(AccountProfile(id="ig_a", username="a", ig_user_id="1"))
    sv = win.settings_view
    win._refresh_all()
    sv.ed_meta_token.setText("STALE")
    found = {"access_token": "PAGE", "app_id": "APP_B", "accounts": [{"username": "a", "ig_user_id": "1"}]}
    AccountConnectDialog(ctx, parent=win).apply_discovered_accounts(found)
    win._refresh_all()
    sv.apply_to_config()
    assert ctx.get_account_meta_credentials("ig_a")["access_token"] == "PAGE"
    assert ctx.get_account_meta_credentials("default")["app_id"] == "APP_A"  # 다른 앱 값이 섞이지 않는다


def test_settings_follow_wizard_and_renamed_account(ui):
    _app, ctx, win, _ = ui
    sv = win.settings_view
    ctx.config.gas.web_app_url = "https://script.google.com/macros/s/x/exec"
    sv.reload_wizard_fields()
    sv.ed_ig_user.setText("renamed")
    sv.apply_to_config()
    assert ctx.config.gas.web_app_url.endswith("/exec")
    assert ctx.get_active_account().watermark_text == "@renamed"


def test_compose_falls_back_to_active_account_after_deletion(ui):
    _app, ctx, win, _ = ui
    for i in ("b", "c"):
        ctx.config.upsert_account(AccountProfile(id=i, username=i * 3), set_active=i == "b")
    cv = win.compose_view
    cv.refresh()
    cv.cb_account.setCurrentIndex(cv.cb_account.findData("c"))
    ctx.delete_account("c")
    cv.refresh()
    assert cv.cb_account.currentData() == "b"


def test_unexchanged_facebook_token_warns_about_short_life(ui):
    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

    _app, ctx, win, _ = ui
    dlg = AccountConnectDialog(ctx, parent=win)
    base = {"accounts": [{"username": "a", "ig_user_id": "1"}]}
    assert dlg._short_token_warning({**base, "access_token": "EAAx", "exchanged": False})
    assert not dlg._short_token_warning({**base, "access_token": "EAAx", "exchanged": True})
    assert not dlg._short_token_warning({**base, "access_token": IG_TOKEN, "exchanged": False})


@respx.mock
@pytest.mark.parametrize("lost_first", [False, True])
def test_rate_limited_publish_is_retried_unless_an_earlier_reply_was_lost(lost_first):
    from olligi.providers.base import RateLimitError
    from olligi.providers.meta_graph import MetaGraphClient

    base = "https://graph.facebook.com/v21.0"
    limited = httpx.Response(429, json={})
    respx.post(f"{base}/1/media").mock(return_value=httpx.Response(200, json={"id": "c1"}))
    respx.get(f"{base}/c1").mock(side_effect=[httpx.Response(200, json={"status_code": "FINISHED"}), limited, limited])
    respx.post(f"{base}/1/media_publish").mock(side_effect=[httpx.ReadTimeout("lost") if lost_first else limited, limited])
    client = MetaGraphClient("EAAx", "1", sleep_fn=lambda _: None, max_retries=2)
    with pytest.raises(UserActionRequiredError if lost_first else RateLimitError):
        client.publish_single_image("https://cdn.example.com/1.jpg", "c")


def test_unknown_result_does_not_stop_the_rest_of_the_batch(img, tmp_path):
    drive = _Drive(img)
    pipe = _pipeline(tmp_path, drive, _Meta())
    folders = [DriveFolder(id=i, name=i, created_time=i) for i in ("a", "b")]
    pipe.scan_queue = lambda: folders
    drive.list_child_folders = lambda _: folders
    done: list[str] = []

    def process(folder, **_):
        done.append(folder.id)
        if folder.id == "a":
            raise UserActionRequiredError(PUBLISH_UNKNOWN_MESSAGE, reason=PUBLISH_UNKNOWN)

    pipe.process_folder = process
    pipe.config.schedule.batch_limit_count = 2
    with pytest.raises(UserActionRequiredError):
        pipe.run_scheduled_slot()
    assert done == ["a", "b"]


def test_expired_token_folder_resumes_even_if_drive_write_failed(img, tmp_path):
    class Expired(_Meta):
        def publish_single_image(self, url, caption):
            raise TokenExpiredError("만료")

    drive, meta = _Drive(img), _Meta()
    save = drive.update_app_properties

    def offline(file_id, props):
        if props.get(KEY_STATUS) == "PENDING":
            raise ConnectionError("network down")
        return save(file_id, props)

    drive.update_app_properties = offline
    pipe = _pipeline(tmp_path, drive, Expired())
    with pytest.raises(TokenExpiredError):
        pipe.run_scheduled_slot()
    pipe.scan_queue()  # 이때도 Drive 기록은 실패한다
    drive.update_app_properties = save
    pipe.meta_client_factory = lambda *_: meta
    assert pipe.run_scheduled_slot()[0].status == JobStatus.COMPLETED


def test_background_renewal_keeps_unsaved_token(ui):
    _app, ctx, win, _ = ui
    acc = ctx.get_active_account()
    sv = win.settings_view
    win._refresh_all()
    sv.ed_meta_token.setText("TYPED")
    ctx.secrets.set_account_secret(acc.id, "meta_token", "RENEWED")
    win._refresh_all()
    sv.apply_to_config()
    assert ctx.get_account_meta_credentials(acc.id)["access_token"] == "TYPED"


@pytest.mark.parametrize("answer", ["Yes", "No"])
def test_reposting_unknown_result_needs_confirmation(ui, monkeypatch, answer):
    from PySide6.QtWidgets import QMessageBox

    _app, ctx, win, _ = ui
    asked: list[str] = []
    reply = getattr(QMessageBox.StandardButton, answer)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or reply)
    started: list = []
    monkeypatch.setattr(win, "_run_async", started.append)

    ctx.job_repo.upsert_job("f1", "f", "f", "PAUSED", last_error_code=PUBLISH_UNKNOWN)
    win._publish_specific("f1", False, "")
    pid = ctx.direct_repo.create("t", "", ["x"], status="PUBLISHING")
    ctx.recover_direct_posts()
    win._publish_direct(pid, False)
    unsaved = ctx.direct_repo.create("u", "", ["x"], status="PUBLISHING")  # 게시는 됐지만 결과를 저장하지 못한 채 남은 건
    win._publish_direct(unsaved, False)
    assert len(asked) == 3 and len(started) == (3 if answer == "Yes" else 0)

    ctx.job_repo.upsert_job("f1", "f", "f", "PENDING")
    win._publish_specific("f1", False, "")
    assert len(asked) == 3  # 평소에는 묻지 않는다


def test_folder_gas_abandoned_during_the_slot_is_not_posted(img, tmp_path):
    drive, meta = _Drive(img), _Meta()
    pipe = _pipeline(tmp_path, drive, meta)
    scan = pipe.scan_queue

    def scan_then_gas_dies():
        found = scan()
        drive.folder.app_properties.update({KEY_STATUS: "PUBLISHING", KEY_OWNER: "gas"})
        return found

    pipe.scan_queue = scan_then_gas_dies
    pipe.run_scheduled_slot()
    assert meta.calls == 0 and drive.folder.app_properties[KEY_STATUS] == "PAUSED"


def test_wizard_result_wins_over_unsaved_settings_token(ui, monkeypatch):
    _app, ctx, win, _ = ui
    sv = win.settings_view
    sv.ed_meta_token.setText("OLD")

    def wizard(ctx, parent=None):
        ctx.save_meta_credentials(token="NEW")
        return True

    monkeypatch.setattr("olligi.ui.wizard.setup_wizard.open_setup_wizard", wizard)
    win._open_wizard()
    sv.apply_to_config()
    assert ctx.get_account_meta_credentials()["access_token"] == "NEW"
