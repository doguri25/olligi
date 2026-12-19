"""v1.1.0 기능 테스트: Playwright 내장/외장 브라우저 전환, 직접 작성·예약 게시, 시간 설정 UI."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from olligi.browser.chrome_manager import ChromeManager, _playwright_env
from olligi.core.config import AppConfig, ChromeConfig, load_config, save_config
from olligi.core.models import (
    CaptionResult,
    CaptionSource,
    ChromeMode,
    DirectPostStatus,
    JobStatus,
    MediaType,
    PublishResult,
)
from olligi.core.pipeline import PublishPipeline
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.scheduler.cron_manager import CronManager
from olligi.storage.database import Database
from olligi.storage.repositories import DirectPostRepository, JobRepository, LogRepository


def test_builtin_and_external_browser_modes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "1")

    cfg = AppConfig()
    assert cfg.chrome.mode == ChromeMode.BUILTIN_CHROMIUM
    assert cfg.ui.theme == "light"

    cm_builtin = ChromeManager(cfg.chrome)
    assert cm_builtin.is_builtin_mode()
    assert "내장" in cm_builtin.active_engine_label()

    env = _playwright_env()
    assert "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD" not in env
    assert str(tmp_path / "browsers") == env["PLAYWRIGHT_BROWSERS_PATH"]

    cfg.chrome = ChromeConfig(mode=ChromeMode.DEDICATED_PROFILE, debug_port=9333)
    p = save_config(cfg, tmp_path / "config.json")
    loaded = load_config(p)
    assert loaded.chrome.mode == ChromeMode.DEDICATED_PROFILE
    assert "외장" in ChromeManager(loaded.chrome).active_engine_label()


def test_direct_post_repo_pipeline_and_dedupe(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    img1 = tmp_path / "a.jpg"
    img2 = tmp_path / "b.jpg"
    Image.new("RGB", (900, 1100), (79, 70, 229)).save(img1)
    Image.new("RGB", (900, 1100), (236, 72, 153)).save(img2)

    db = Database(tmp_path / "olligi.db")
    direct_repo = DirectPostRepository(db)
    job_repo = JobRepository(db)
    log_repo = LogRepository(db)

    class _FakeHost:
        def __init__(self):
            self.cleaned: list[str] = []

        def publish_temp(self, local_path: Path, mime_type: str = "image/jpeg"):
            return f"https://cdn.example.com/{local_path.name}", local_path.name

        def cleanup(self, h: str) -> None:
            self.cleaned.append(h)

    class _FakeMeta:
        def __init__(self):
            self.calls = 0

        def publish_carousel(self, urls, caption):
            self.calls += 1
            return PublishResult(ig_media_id="IG_DIRECT_777", media_type=MediaType.CAROUSEL)

    class _FakeAI:
        name = "gemini_api"

        def is_available(self) -> bool:
            return True

        def generate_caption(self, req):
            return CaptionResult(text="자동 캡션 #테스트", provider_used=CaptionSource.GEMINI_API)

    host = _FakeHost()
    meta = _FakeMeta()
    cfg = AppConfig()
    pipeline = PublishPipeline(
        config=cfg,
        drive_client=None,
        ai_orchestrator=AIOrchestrator({"gemini_api": _FakeAI()}, {}, ["gemini_api"], []),
        meta_client_factory=lambda: meta,
        job_repo=job_repo,
        log_repo=log_repo,
        media_host_factory=lambda _: host,
        direct_post_repo=direct_repo,
    )

    pid = direct_repo.create(
        title="직접예약_캐러셀",
        caption_text="직접 입력한 캡션 #올리기도우미",
        media_paths=[str(img1), str(img2)],
        media_type="CAROUSEL",
        compose_mode="MODE_2",
        aspect_ratio="4:5",
        scheduled_at=(datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
    )
    assert direct_repo.count_scheduled() == 1

    # 드라이런
    dry = pipeline.publish_direct_post(pid, dry_run=True)
    assert dry.status == JobStatus.READY
    assert len(dry.rendered_paths) == 2
    assert direct_repo.get(pid)["status"] == DirectPostStatus.SCHEDULED.value

    # 실제 게시
    pub = pipeline.publish_direct_post(pid, dry_run=False)
    assert pub.status == JobStatus.COMPLETED
    assert pub.ig_media_id == "IG_DIRECT_777"
    assert len(host.cleaned) == 2
    assert direct_repo.count_completed() == 1

    # 중복 게시 차단
    dup = pipeline.publish_direct_post(pid, dry_run=False)
    assert dup.status == JobStatus.COMPLETED
    assert meta.calls == 1


def test_cron_manager_preserves_direct_post_on_reload():
    cfg = AppConfig().schedule
    fired: list[int] = []
    cm = CronManager(cfg, on_publish_slot=lambda _: None, on_direct_post=fired.append)
    cm.start()
    try:
        future = datetime.now(timezone.utc) + timedelta(hours=2)
        cm.schedule_direct_post(42, future)
        assert cm._scheduler.get_job("direct_post_42") is not None
        # 정기 스케줄 reload 후에도 직접 예약 잡 유지 확인
        cfg.times = ["09:30", "19:45"]
        cm.reload(cfg)
        assert cm._scheduler.get_job("direct_post_42") is not None
        assert cm._scheduler.get_job("publish_09_30") is not None
        assert cm._scheduler.get_job("publish_19_45") is not None
        assert cm.next_run_time() is not None
        cm.cancel_direct_post(42)
        assert cm._scheduler.get_job("direct_post_42") is None
    finally:
        cm.stop()


def test_headless_ui_compose_settings_and_theme(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None

    ctx = AppContext()
    ctx.scheduler.start()
    try:
        win = MainWindow(ctx)
        # 직접 작성 · 예약 스튜디오에서 사진/글 입력 후 예약 저장
        sample = tmp_path / "post.jpg"
        Image.new("RGB", (800, 1000), (99, 102, 241)).save(sample)
        win.compose_view.ed_title.setText("UI 예약 테스트")
        win.compose_view.ed_caption.setPlainText("멋진 하루 #올리기도우미")
        win.compose_view.add_media_files([sample])
        post_id = win.compose_view.create_post_record(publish_now=False)
        assert post_id is not None
        assert ctx.direct_repo.count_scheduled() == 1

        # 설정 화면에서 업로드 시간 추가, 브라우저 모드 변경, 다크 테마 전환
        win.settings_view.add_time_slot("15:30")
        ext_idx = win.settings_view.cb_chrome_mode.findData(ChromeMode.DEDICATED_PROFILE.value)
        win.settings_view.cb_chrome_mode.setCurrentIndex(ext_idx)
        win.settings_view.cb_theme.setCurrentIndex(1)  # dark
        win.settings_view._day_buttons["SUN"].setChecked(False)
        new_theme = win.settings_view.apply_to_config()

        assert new_theme == "dark"
        assert "15:30" in ctx.config.schedule.times
        assert "SUN" not in ctx.config.schedule.active_days
        assert ctx.config.chrome.mode == ChromeMode.DEDICATED_PROFILE
        assert ctx.config.ui.theme == "dark"
        win.close()
    finally:
        ctx.scheduler.stop()
