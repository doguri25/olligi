"""SQLite CRUD 리포지토리."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from olligi.storage.database import Database
from olligi.storage.secrets import redact_text


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert_job(
        self,
        drive_folder_id: str,
        original_name: str,
        current_name: str,
        status: str,
        media_type: str = "IMAGE",
        caption_source: str | None = None,
        caption_text: str | None = None,
        template_source: str | None = None,
        compose_mode: str = "MODE_1",
        ig_media_id: str | None = None,
        ig_permalink: str | None = None,
        retry_count: int = 0,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
        scheduled_slot: str | None = None,
        drive_created_at: str | None = None,
        published_at: str | None = None,
    ) -> int:
        now = _utc_now()
        safe_err = redact_text(last_error_message) if last_error_message else None
        with self.db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM jobs WHERE drive_folder_id = ?", (drive_folder_id,)
            ).fetchone()
            if existing:
                job_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE jobs SET
                        current_name = ?, status = ?, media_type = ?,
                        caption_source = COALESCE(?, caption_source),
                        caption_text = COALESCE(?, caption_text),
                        template_source = COALESCE(?, template_source),
                        compose_mode = ?,
                        ig_media_id = COALESCE(?, ig_media_id),
                        ig_permalink = COALESCE(?, ig_permalink),
                        retry_count = ?,
                        last_error_code = ?,
                        last_error_message = ?,
                        scheduled_slot = COALESCE(?, scheduled_slot),
                        published_at = COALESCE(?, published_at),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        current_name,
                        status,
                        media_type,
                        caption_source,
                        caption_text,
                        template_source,
                        compose_mode,
                        ig_media_id,
                        ig_permalink,
                        retry_count,
                        last_error_code,
                        safe_err,
                        scheduled_slot,
                        published_at,
                        now,
                        job_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO jobs (
                        drive_folder_id, original_name, current_name, status, media_type,
                        caption_source, caption_text, template_source, compose_mode,
                        ig_media_id, ig_permalink, retry_count, last_error_code, last_error_message,
                        scheduled_slot, drive_created_at, published_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        drive_folder_id,
                        original_name,
                        current_name,
                        status,
                        media_type,
                        caption_source,
                        caption_text,
                        template_source,
                        compose_mode,
                        ig_media_id,
                        ig_permalink,
                        retry_count,
                        last_error_code,
                        safe_err,
                        scheduled_slot,
                        drive_created_at,
                        published_at,
                        now,
                        now,
                    ),
                )
                job_id = int(cur.lastrowid)
            conn.commit()
            return job_id

    def get_by_folder_id(self, drive_folder_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE drive_folder_id = ?", (drive_folder_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_jobs(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY queue_order ASC, drive_created_at ASC, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY updated_at DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def summary_counts(self) -> dict[str, int]:
        counts = {"PENDING": 0, "READY": 0, "COMPLETED": 0, "FAILED": 0, "PAUSED": 0}
        with self.db.connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall()
            for r in rows:
                counts[str(r["status"])] = int(r["cnt"])
        return counts


class LogRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(
        self,
        level: str,
        stage: str,
        message: str,
        executor: str = "DESKTOP",
        job_id: int | None = None,
        meta: dict[str, Any] | None = None,
    ) -> int:
        safe_msg = redact_text(message)
        meta_json = redact_text(json.dumps(meta, ensure_ascii=False)) if meta else None
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO publish_logs (job_id, level, stage, executor, message, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, level.upper(), stage.upper(), executor, safe_msg, meta_json, _utc_now()),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_logs(
        self,
        level: str | None = None,
        stage: str | None = None,
        limit: int = 300,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if level and level != "ALL":
            clauses.append("level = ?")
            params.append(level.upper())
        if stage and stage != "ALL":
            clauses.append("stage = ?")
            params.append(stage.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM publish_logs {where} ORDER BY id DESC LIMIT ?", params
            ).fetchall()
            return [dict(r) for r in rows]


class TokenStateRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert(
        self,
        provider: str,
        status: str,
        account_label: str | None = None,
        issued_at: str | None = None,
        expires_at: str | None = None,
    ) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO token_state (provider, account_label, issued_at, expires_at, last_verified_at, status)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET
                    account_label = COALESCE(excluded.account_label, account_label),
                    issued_at = COALESCE(excluded.issued_at, issued_at),
                    expires_at = COALESCE(excluded.expires_at, expires_at),
                    last_verified_at = excluded.last_verified_at,
                    status = excluded.status
                """,
                (provider, account_label, issued_at, expires_at, _utc_now(), status),
            )
            conn.commit()

    def get(self, provider: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM token_state WHERE provider = ?", (provider,)
            ).fetchone()
            return dict(row) if row else None


class DirectPostRepository:
    """앱 내 직접 작성·예약 게시물 CRUD 리포지토리."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        try:
            d["media_paths"] = json.loads(d.get("media_paths_json") or "[]")
        except Exception:
            d["media_paths"] = []
        d["sync_to_drive"] = bool(d.get("sync_to_drive", 0))
        return d

    def create(
        self,
        title: str,
        caption_text: str,
        media_paths: list[str],
        media_type: str = "IMAGE",
        compose_mode: str = "MODE_1",
        aspect_ratio: str = "4:5",
        template_path: str | None = None,
        headline_text: str | None = None,
        scheduled_at: str | None = None,
        sync_to_drive: bool = False,
        status: str = "SCHEDULED",
        account_id: str = "default",
    ) -> int:
        now = _utc_now()
        paths_json = json.dumps(media_paths, ensure_ascii=False)
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO direct_posts (
                    account_id, title, caption_text, media_paths_json, media_type, compose_mode, aspect_ratio,
                    template_path, headline_text, scheduled_at, sync_to_drive, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account_id or "default",
                    title.strip() or "직접 작성 게시물",
                    caption_text,
                    paths_json,
                    media_type,
                    compose_mode,
                    aspect_ratio,
                    template_path,
                    headline_text,
                    scheduled_at,
                    1 if sync_to_drive else 0,
                    status,
                    now,
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get(self, post_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM direct_posts WHERE id = ?", (post_id,)).fetchone()
            return self._row_to_dict(row) if row else None

    def list_posts(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM direct_posts WHERE status = ? ORDER BY scheduled_at ASC, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM direct_posts ORDER BY COALESCE(scheduled_at, created_at) DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def list_scheduled(self) -> list[dict[str, Any]]:
        return self.list_posts(status="SCHEDULED", limit=500)

    def count_scheduled(self) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM direct_posts WHERE status = 'SCHEDULED'"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def count_completed(self) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM direct_posts WHERE status = 'COMPLETED'"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def update_status(
        self,
        post_id: int,
        status: str,
        ig_media_id: str | None = None,
        ig_permalink: str | None = None,
        last_error: str | None = None,
        published_at: str | None = None,
    ) -> None:
        safe_err = redact_text(last_error) if last_error else None
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE direct_posts SET
                    status = ?,
                    ig_media_id = COALESCE(?, ig_media_id),
                    ig_permalink = COALESCE(?, ig_permalink),
                    last_error = ?,
                    published_at = COALESCE(?, published_at),
                    updated_at = ?
                WHERE id = ?
                """,
                (status, ig_media_id, ig_permalink, safe_err, published_at, _utc_now(), post_id),
            )
            conn.commit()

    def update_post(self, post_id: int, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "account_id", "title", "caption_text", "media_paths_json", "media_type", "compose_mode",
            "aspect_ratio", "template_path", "headline_text", "scheduled_at", "sync_to_drive", "status",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "media_paths" in fields:
            updates["media_paths_json"] = json.dumps(fields["media_paths"], ensure_ascii=False)
        if "sync_to_drive" in updates:
            updates["sync_to_drive"] = 1 if updates["sync_to_drive"] else 0
        if not updates:
            return
        updates["updated_at"] = _utc_now()
        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        params = list(updates.values()) + [post_id]
        with self.db.connect() as conn:
            conn.execute(f"UPDATE direct_posts SET {set_clause} WHERE id = ?", params)
            conn.commit()

    def delete(self, post_id: int) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM direct_posts WHERE id = ?", (post_id,))
            conn.commit()
