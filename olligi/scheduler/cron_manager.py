"""매일 12:00 / 18:00 / 21:00 정기 예약 및 앱 내 직접 지정 시각(DateTrigger) 스케줄러."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from apscheduler.events import EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from olligi.core.config import ScheduleConfig

logger = logging.getLogger(__name__)

DAY_MAP = {
    "MON": "mon",
    "TUE": "tue",
    "WED": "wed",
    "THU": "thu",
    "FRI": "fri",
    "SAT": "sat",
    "SUN": "sun",
}


class CronManager:
    """APScheduler BackgroundScheduler 래퍼 (정기 슬롯 + 직접 예약 DateTrigger)."""

    def __init__(
        self,
        schedule_config: ScheduleConfig,
        on_publish_slot: Callable[[str], None],
        on_prepare_slot: Callable[[str], None] | None = None,
        on_token_check: Callable[[], None] | None = None,
        on_direct_post: Callable[[int], None] | None = None,
        on_missed: Callable[[str], None] | None = None,
    ) -> None:
        self.config = schedule_config
        self.on_publish_slot = on_publish_slot
        self.on_prepare_slot = on_prepare_slot
        self.on_token_check = on_token_check
        self.on_direct_post = on_direct_post
        self._scheduler = BackgroundScheduler()
        if on_missed:  # PC 절전 등으로 유예 시간을 넘긴 잡은 실행되지 않고 사라진다
            self._scheduler.add_listener(lambda event: on_missed(event.job_id), EVENT_JOB_MISSED)
        self._started = False
        self.paused = False

    def _tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.config.timezone)
        except Exception:
            return ZoneInfo("Asia/Seoul")

    def start(self) -> None:
        if not self._started:
            self._scheduler.start()
            self._started = True
        self.reload(self.config)

    def stop(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self._scheduler.pause()
        else:
            self._scheduler.resume()

    def reload(self, config: ScheduleConfig) -> None:
        """정기 크론 잡만 교체하고 직접 예약(direct_post_*) 잡은 보존한다."""
        self.config = config
        for job in list(self._scheduler.get_jobs()):
            if not job.id.startswith("direct_post_"):
                self._scheduler.remove_job(job.id)
        tz = self._tz()
        if self.on_token_check:
            self._scheduler.add_job(
                func=self.on_token_check,
                trigger=CronTrigger(hour=9, minute=0, timezone=tz),
                id="daily_token_check",
                misfire_grace_time=3600,
                replace_existing=True,
            )

        days = ",".join(DAY_MAP[d.upper()] for d in config.active_days if d.upper() in DAY_MAP)
        if not config.enabled or not days:
            logger.info("정기 스케줄러 비활성화 상태입니다.")
            return

        for hhmm in config.times:
            parts = hhmm.strip().split(":")
            if len(parts) != 2:
                continue
            try:
                hour, minute = int(parts[0]), int(parts[1])
                if not (0 <= hour <= 23 and 0 <= minute <= 59):
                    continue
            except ValueError:
                continue

            slot_id = f"{hour:02d}:{minute:02d}"
            self._scheduler.add_job(
                func=lambda s=slot_id: self.on_publish_slot(s),
                trigger=CronTrigger(day_of_week=days, hour=hour, minute=minute, timezone=tz),
                id=f"publish_{hour:02d}_{minute:02d}",
                misfire_grace_time=300,
                replace_existing=True,
            )

            if self.on_prepare_slot and config.prepare_minutes_before > 0:
                ref = datetime(2026, 1, 1, hour, minute) - timedelta(minutes=config.prepare_minutes_before)
                self._scheduler.add_job(
                    func=lambda s=slot_id: self.on_prepare_slot(s),
                    trigger=CronTrigger(day_of_week=days, hour=ref.hour, minute=ref.minute, timezone=tz),
                    id=f"prepare_{hour:02d}_{minute:02d}",
                    misfire_grace_time=300,
                    replace_existing=True,
                )

    def schedule_direct_post(self, post_id: int, run_at: datetime) -> None:
        if not self.on_direct_post:
            return
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=self._tz())
        self._scheduler.add_job(
            func=lambda pid=post_id: self.on_direct_post(pid),  # type: ignore[misc]
            trigger=DateTrigger(run_date=run_at),
            id=f"direct_post_{post_id}",
            misfire_grace_time=3600,
            replace_existing=True,
        )

    def cancel_direct_post(self, post_id: int) -> None:
        job_id = f"direct_post_{post_id}"
        if self._scheduler.get_job(job_id) is not None:
            self._scheduler.remove_job(job_id)

    def sync_direct_posts(self, posts: list[dict[str, Any]]) -> None:
        """DB의 SCHEDULED 상태 직접 예약 건들을 APScheduler DateTrigger와 동기화한다."""
        for job in list(self._scheduler.get_jobs()):
            if job.id.startswith("direct_post_"):
                self._scheduler.remove_job(job.id)
        now = datetime.now(timezone.utc)
        for post in posts:
            sched_str = post.get("scheduled_at")
            if not sched_str or post.get("status") != "SCHEDULED":
                continue
            try:
                dt = datetime.fromisoformat(str(sched_str).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=self._tz())
                # 1시간 이상 지난 과거 건이 아니면 스케줄 등록 (misfire 유예 활용)
                if dt >= now - timedelta(hours=1):
                    self.schedule_direct_post(int(post["id"]), dt)
            except Exception:
                continue

    def next_run_time(self) -> datetime | None:
        if not self._started or self.paused:
            return None
        times = [
            job.next_run_time
            for job in self._scheduler.get_jobs()
            if (job.id.startswith("publish_") or job.id.startswith("direct_post_"))
            and job.next_run_time is not None
        ]
        return min(times) if times else None
