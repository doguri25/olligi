"""폴더 상태 머신 및 멱등성/락 단위 테스트."""

from datetime import datetime, timedelta, timezone

import pytest

from olligi.core.models import DriveFolder, JobStatus
from olligi.core.state_machine import (
    KEY_IG_MEDIA_ID,
    KEY_LOCK_UNTIL,
    KEY_OWNER,
    KEY_RETRY_COUNT,
    KEY_STATUS,
    FolderStateMachine,
)


def test_completed_and_ignored_suffixes():
    sm = FolderStateMachine(completed_suffix="_완료", ignore_suffix="_보류")
    done = DriveFolder(id="1", name="신제품_완료")
    hold = DriveFolder(id="2", name="초안_보류")
    assert sm.get_status(done) == JobStatus.COMPLETED
    assert not sm.can_process(done)
    assert sm.get_status(hold) == JobStatus.PAUSED
    assert not sm.can_process(hold)


def test_ig_media_id_blocks_duplicate_and_detects_rename_only():
    sm = FolderStateMachine()
    f = DriveFolder(id="10", name="게시물A", app_properties={KEY_IG_MEDIA_ID: "1800012345"})
    assert sm.get_status(f) == JobStatus.COMPLETED
    assert not sm.can_process(f)
    assert sm.needs_rename_only(f)

    f_done = DriveFolder(id="11", name="게시물A_완료", app_properties={KEY_IG_MEDIA_ID: "1800012345"})
    assert not sm.needs_rename_only(f_done)


def test_lock_ttl_active_vs_expired():
    sm = FolderStateMachine(lock_ttl_minutes=10)
    now = datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc)
    locked = DriveFolder(
        id="20",
        name="폴더1",
        app_properties={
            KEY_STATUS: "PUBLISHING",
            KEY_OWNER: "gas",
            KEY_LOCK_UNTIL: (now + timedelta(minutes=5)).isoformat(),
        },
    )
    assert not sm.can_process(locked, owner="desktop", now=now)
    assert sm.can_process(locked, owner="gas", now=now)

    expired = DriveFolder(
        id="21",
        name="폴더2",
        app_properties={
            KEY_STATUS: "PUBLISHING",
            KEY_OWNER: "gas",
            KEY_LOCK_UNTIL: (now - timedelta(minutes=1)).isoformat(),
        },
    )
    assert sm.can_process(expired, owner="desktop", now=now)


def test_max_retries_and_name_collision():
    sm = FolderStateMachine(max_retries=3)
    f = DriveFolder(id="30", name="실패폴더", app_properties={KEY_STATUS: "FAILED", KEY_RETRY_COUNT: "3"})
    assert not sm.can_process(f)
    assert sm.make_completed_name("글", existing_names={"글_완료"}) == "글_완료_2"
    with pytest.raises(ValueError):
        sm.assert_transition(JobStatus.COMPLETED, JobStatus.PENDING)
