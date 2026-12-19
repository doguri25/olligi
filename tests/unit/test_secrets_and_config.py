"""설정, Keyring, 로그 마스킹, 안전 가드, SQLite 리포지토리 단위 테스트."""

from pathlib import Path

import pytest

from olligi.browser.safety_guard import SafetyGuard
from olligi.core.config import AppConfig, load_config, save_config
from olligi.core.models import BatchLimitMode, ComposeMode, QueueSort
from olligi.providers.base import UserActionRequiredError
from olligi.storage.database import Database
from olligi.storage.repositories import JobRepository, LogRepository
from olligi.storage.secrets import SecretStore, redact_text


def test_default_config_and_roundtrip(tmp_path: Path):
    cfg = AppConfig()
    assert cfg.drive.queue_folder_name == "올리기도우미_대기열"
    assert cfg.drive.templates_folder_name == "올리기도우미_템플릿"
    assert cfg.drive.completed_suffix == "_완료"
    assert cfg.schedule.times == ["12:00", "18:00", "21:00"]
    assert cfg.schedule.batch_limit_mode == BatchLimitMode.COUNT
    assert cfg.schedule.batch_limit_count == 1
    assert cfg.schedule.queue_sort == QueueSort.FIFO
    assert cfg.template.compose_mode == ComposeMode.MODE_1
    assert cfg.instagram.target_username == "eueuruaa"
    assert cfg.instagram.reels_enabled is False

    cfg.instagram.reels_enabled = True
    p = save_config(cfg, tmp_path / "config.json")
    loaded = load_config(p)
    assert loaded.instagram.reels_enabled is True


def test_secret_redaction_and_memory_store():
    msg = "token=EAABsbCS1iHgBO1234567890abcdef key=AIzaSyDummyKey123456789012345 claude=sk-ant-api03-abcdef123456"
    masked = redact_text(msg)
    assert "EAABsbCS" not in masked
    assert "AIzaSyDummy" not in masked
    assert "sk-ant-api03" not in masked

    store = SecretStore(use_memory=True)
    store.set("gemini_api_key", "secret-val")
    assert store.get("gemini_api_key") == "secret-val"
    store.delete("gemini_api_key")
    assert store.get("gemini_api_key") is None


def test_safety_guard_halts_on_login_and_captcha():
    guard = SafetyGuard()
    with pytest.raises(UserActionRequiredError) as exc1:
        guard.check_url_and_text("https://accounts.google.com/signin/v2/identifier")
    assert exc1.value.reason == "LOGIN_REQUIRED"

    with pytest.raises(UserActionRequiredError) as exc2:
        guard.check_url_and_text("https://gemini.google.com/app", has_captcha_elem=True)
    assert exc2.value.reason == "CAPTCHA_DETECTED"

    with pytest.raises(UserActionRequiredError) as exc3:
        guard.check_url_and_text("https://claude.ai/new", body_text="Please verify you are human")
    assert exc3.value.reason == "CHALLENGE_DETECTED"


def test_sqlite_repositories(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    jobs = JobRepository(db)
    logs = LogRepository(db)

    jid = jobs.upsert_job("f1", "원본폴더", "원본폴더", "PENDING")
    assert jid > 0
    jobs.upsert_job("f1", "원본폴더", "원본폴더_완료", "COMPLETED", ig_media_id="999")
    assert jobs.summary_counts()["COMPLETED"] == 1

    logs.add("INFO", "PUBLISH", "token=EAAB1234567890123456789012345 완료", job_id=jid)
    rows = logs.list_logs(level="INFO")
    assert len(rows) == 1
    assert "EAAB1234567890" not in rows[0]["message"]
