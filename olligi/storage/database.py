"""SQLite 데이터베이스 초기화 및 스키마 관리."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from olligi.core.config import get_db_path

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jobs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    drive_folder_id     TEXT NOT NULL UNIQUE,
    original_name       TEXT NOT NULL,
    current_name        TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN (
                            'PENDING','PREPARING','READY','PUBLISHING','COMPLETED','FAILED','PAUSED'
                        )),
    media_type          TEXT NOT NULL DEFAULT 'IMAGE' CHECK (media_type IN ('IMAGE','CAROUSEL','REELS')),
    caption_source      TEXT CHECK (caption_source IN ('TXT_FILE','GEMINI_API','CLAUDE_API','GEMINI_WEB','CLAUDE_WEB')),
    caption_text        TEXT,
    template_source     TEXT CHECK (template_source IN ('FOLDER','SHARED_RULE','SHARED_DEFAULT','SHARED_FALLBACK','AI_GENERATED','BUILTIN')),
    compose_mode        TEXT NOT NULL DEFAULT 'MODE_1',
    queue_order         INTEGER NOT NULL DEFAULT 0,
    ig_media_id         TEXT,
    ig_permalink        TEXT,
    retry_count         INTEGER NOT NULL DEFAULT 0,
    last_error_code     TEXT,
    last_error_message  TEXT,
    scheduled_slot      TEXT,
    drive_created_at    TEXT,
    published_at        TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS job_assets (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    sort_index          INTEGER NOT NULL,
    drive_file_id       TEXT NOT NULL,
    file_name           TEXT NOT NULL,
    mime_type           TEXT NOT NULL,
    local_raw_path      TEXT,
    local_rendered_path TEXT,
    rendered_drive_id   TEXT,
    temp_public_url     TEXT,
    public_url_active   INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS publish_logs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    level               TEXT NOT NULL CHECK (level IN ('DEBUG','INFO','WARN','ERROR')),
    stage               TEXT NOT NULL,
    executor            TEXT NOT NULL,
    message             TEXT NOT NULL,
    meta_json           TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS templates_cache (
    drive_file_id       TEXT PRIMARY KEY,
    file_name           TEXT NOT NULL,
    aspect_hint         TEXT,
    local_path          TEXT NOT NULL,
    modified_time       TEXT NOT NULL,
    synced_at           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS token_state (
    provider            TEXT PRIMARY KEY,
    account_label       TEXT,
    issued_at           TEXT,
    expires_at          TEXT,
    last_verified_at    TEXT,
    status              TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS direct_posts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id          TEXT NOT NULL DEFAULT 'default',
    title               TEXT NOT NULL,
    caption_text        TEXT NOT NULL DEFAULT '',
    media_paths_json    TEXT NOT NULL,
    media_type          TEXT NOT NULL DEFAULT 'IMAGE' CHECK (media_type IN ('IMAGE','CAROUSEL','REELS')),
    compose_mode        TEXT NOT NULL DEFAULT 'MODE_1',
    aspect_ratio        TEXT NOT NULL DEFAULT '4:5',
    template_path       TEXT,
    headline_text       TEXT,
    scheduled_at        TEXT,
    sync_to_drive       INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'SCHEDULED' CHECK (status IN (
                            'DRAFT','SCHEDULED','PUBLISHING','COMPLETED','FAILED','CANCELLED'
                        )),
    ig_media_id         TEXT,
    ig_permalink        TEXT,
    last_error          TEXT,
    published_at        TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_order ON jobs(status, queue_order, drive_created_at);
CREATE INDEX IF NOT EXISTS idx_logs_job_time ON publish_logs(job_id, created_at);
CREATE INDEX IF NOT EXISTS idx_direct_posts_status_time ON direct_posts(status, scheduled_at);
"""


class Database:
    """Thread-safe SQLite connection manager."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or get_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # 기존 v1.1.0 DB 마이그레이션: direct_posts.account_id 컬럼 자동 추가
            cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(direct_posts)").fetchall()}
            if "account_id" not in cols:
                conn.execute("ALTER TABLE direct_posts ADD COLUMN account_id TEXT NOT NULL DEFAULT 'default'")
            conn.commit()
