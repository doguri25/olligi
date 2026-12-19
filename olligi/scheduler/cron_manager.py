"""매일 12:00 / 18:00 / 21:00 (설정 가능) 예약 스케줄러."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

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
    """APScheduler BackgroundScheduler 래퍼."""

    def __init__(
        self,
        schedule_config: ScheduleConfig,
        on_publish_slot: Callable[[str], None],
        on_prepare_slot: Callable[[str], None] | None = None,
        on_token_check: Callable[[], None] | None = None,
    ) -> None:
        self.config = schedule_config
        self.on_publish_slot = on_publish_slot
        self.on_prepare_slot = on_prepare_slot
        self.on_token_check = on_token_check
        self._scheduler = BackgroundScheduler()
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
        self.config = config
        self._scheduler.remove_all_jobs()
        if not config.enabled:
            logger.info("스케줄러 비활성화 상태입니다.")
            return

        tz = self._tz()
        days = ",".join(DAY_MAP[d.upper()] for d in config.active_days if d.upper() in DAY_MAP) or "*"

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

        if self.on_token_check:
            self._scheduler.add_job(
                func=self.on_token_check,
                trigger=CronTrigger(hour=9, minute=0, timezone=tz),
                id="daily_token_check",
                misfire_grace_time=3600,
                replace_existing=True,
            )

    def next_run_time(self) -> datetime | None:
        if not self._started or self.paused:
            return None
        times = [
            job.next_run_time
            for job in self._scheduler.get_jobs()
            if job.id.startswith("publish_") and job.next_run_time is not None
        ]
        return min(times) if times else None
