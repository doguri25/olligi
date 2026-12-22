"""폴더 상태 머신 및 분산 락/멱등성 가드."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from olligi.core.models import DriveFolder, JobStatus

# appProperties 키 (새 키와 레거시 autoinsta_ 접두어 호환 지원)
KEY_STATUS = "olligi_status"
KEY_OWNER = "olligi_owner"
KEY_LOCK_UNTIL = "olligi_lock_until"
KEY_IG_MEDIA_ID = "olligi_ig_media_id"
KEY_RETRY_COUNT = "olligi_retry_count"
KEY_LAST_ERROR = "olligi_last_error"
KEY_CAPTION_FILE_ID = "olligi_caption_file_id"

LEGACY_IG_MEDIA_ID_KEY = "autoinsta_ig_media_id"
LEGACY_STATUS_KEY = "autoinsta_status"

VALID_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.PENDING: {JobStatus.PREPARING, JobStatus.PAUSED, JobStatus.FAILED, JobStatus.COMPLETED},
    JobStatus.PREPARING: {JobStatus.READY, JobStatus.PUBLISHING, JobStatus.FAILED, JobStatus.PENDING, JobStatus.PAUSED},
    JobStatus.READY: {JobStatus.PUBLISHING, JobStatus.PREPARING, JobStatus.FAILED, JobStatus.PAUSED},
    JobStatus.PUBLISHING: {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.READY},
    JobStatus.FAILED: {JobStatus.PENDING, JobStatus.PREPARING, JobStatus.READY, JobStatus.PUBLISHING, JobStatus.COMPLETED, JobStatus.PAUSED},
    JobStatus.PAUSED: {JobStatus.PENDING, JobStatus.PREPARING, JobStatus.READY},
    JobStatus.COMPLETED: {JobStatus.COMPLETED},
}

DEFAULT_LOCK_TTL_MINUTES = 10
MAX_RETRY_COUNT = 3


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


class FolderStateMachine:
    """Google Drive 폴더명 접미사 및 appProperties 기반 상태 판별기."""

    def __init__(
        self,
        completed_suffix: str = "_완료",
        ignore_suffix: str = "_보류",
        lock_ttl_minutes: int = DEFAULT_LOCK_TTL_MINUTES,
        max_retries: int = MAX_RETRY_COUNT,
    ) -> None:
        self.completed_suffix = completed_suffix
        self.ignore_suffix = ignore_suffix
        self.lock_ttl_minutes = lock_ttl_minutes
        self.max_retries = max_retries

    def is_completed_name(self, folder_name: str) -> bool:
        # 이름이 겹치면 make_completed_name이 '_완료_2'처럼 번호를 붙인다
        return bool(self.completed_suffix) and bool(
            re.search(rf"{re.escape(self.completed_suffix)}(_\d+)?$", folder_name)
        )

    def is_ignored_name(self, folder_name: str) -> bool:
        return bool(self.ignore_suffix) and folder_name.endswith(self.ignore_suffix)

    def get_ig_media_id(self, folder: DriveFolder) -> str | None:
        props = folder.app_properties or {}
        val = props.get(KEY_IG_MEDIA_ID) or props.get(LEGACY_IG_MEDIA_ID_KEY)
        return val.strip() if val else None

    def get_status(self, folder: DriveFolder) -> JobStatus:
        if self.is_completed_name(folder.name) or self.get_ig_media_id(folder):
            return JobStatus.COMPLETED
        if self.is_ignored_name(folder.name):
            return JobStatus.PAUSED
        props = folder.app_properties or {}
        raw = props.get(KEY_STATUS) or props.get(LEGACY_STATUS_KEY)
        if not raw:
            return JobStatus.PENDING
        try:
            return JobStatus(raw)
        except ValueError:
            return JobStatus.PENDING

    def get_retry_count(self, folder: DriveFolder) -> int:
        raw = (folder.app_properties or {}).get(KEY_RETRY_COUNT, "0")
        try:
            return int(raw)
        except ValueError:
            return 0

    def needs_rename_only(self, folder: DriveFolder) -> bool:
        """게시는 완료(ig_media_id 존재)했으나 폴더명에 _완료 리네임이 누락된 상태인지 판별한다."""
        return bool(self.get_ig_media_id(folder)) and not self.is_completed_name(folder.name)

    def is_lock_active(self, folder: DriveFolder, now: datetime | None = None) -> bool:
        props = folder.app_properties or {}
        lock_until = _parse_iso(props.get(KEY_LOCK_UNTIL))
        if not lock_until:
            return False
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        return current < lock_until

    def can_process(
        self,
        folder: DriveFolder,
        owner: str = "desktop",
        now: datetime | None = None,
    ) -> bool:
        """폴더를 새로 집어 처리(준비/게시)해도 안전한지 검증한다."""
        if self.is_completed_name(folder.name):
            return False
        if self.is_ignored_name(folder.name):
            return False
        if self.get_ig_media_id(folder):
            return False

        status = self.get_status(folder)
        if status == JobStatus.PAUSED:
            return False
        if status == JobStatus.FAILED and self.get_retry_count(folder) >= self.max_retries:
            return False

        props = folder.app_properties or {}
        current_owner = props.get(KEY_OWNER)
        if status in (JobStatus.PREPARING, JobStatus.PUBLISHING):
            if self.is_lock_active(folder, now=now) and current_owner != owner:
                return False
        return True

    def make_completed_name(self, folder_name: str, existing_names: set[str] | None = None) -> str:
        if self.is_completed_name(folder_name):
            return folder_name
        candidate = f"{folder_name}{self.completed_suffix}"
        if not existing_names or candidate not in existing_names:
            return candidate
        idx = 2
        while f"{candidate}_{idx}" in existing_names:
            idx += 1
        return f"{candidate}_{idx}"

    def build_lock_props(
        self,
        status: JobStatus,
        owner: str = "desktop",
        now: datetime | None = None,
        extra: dict[str, str] | None = None,
    ) -> dict[str, str]:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        props: dict[str, str] = {
            KEY_STATUS: status.value,
            KEY_OWNER: owner,
        }
        if status in (JobStatus.PREPARING, JobStatus.PUBLISHING):
            lock_until = current + timedelta(minutes=self.lock_ttl_minutes)
            props[KEY_LOCK_UNTIL] = lock_until.isoformat()
        else:
            props[KEY_LOCK_UNTIL] = ""
        if extra:
            props.update(extra)
        return props

    @staticmethod
    def assert_transition(current: JobStatus, target: JobStatus) -> None:
        allowed = VALID_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise ValueError(f"허용되지 않은 상태 전이: {current.value} -> {target.value}")
