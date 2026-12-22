"""앱 전역 의존성 주입(DI) 컨테이너 — 빠른 첫 실행을 위해 무거운 모듈은 지연 임포트."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from olligi.browser.chrome_manager import ChromeManager
from olligi.core.config import TOKEN_NEVER_EXPIRES, AccountProfile, AppConfig, load_config, save_config
from olligi.core.models import DirectPostStatus
from olligi.providers.base import PUBLISH_UNKNOWN_MESSAGE
from olligi.storage.database import Database
from olligi.storage.repositories import (
    DirectPostRepository,
    JobRepository,
    LogRepository,
)
from olligi.storage.secrets import (
    CLAUDE_API_KEY,
    GAS_HMAC_SECRET,
    GEMINI_API_KEY,
    GOOGLE_OAUTH_CLIENT_JSON,
    GOOGLE_OAUTH_TOKEN_JSON,
    META_APP_ID,
    META_APP_SECRET,
    META_IG_USER_ID,
    META_LONG_LIVED_TOKEN,
    S3_ACCESS_KEY_ID,
    S3_SECRET_ACCESS_KEY,
    SecretStore,
)

if TYPE_CHECKING:
    from olligi.browser.gas_deploy import GasDeployAssistant
    from olligi.browser.meta_setup import MetaSetupAssistant
    from olligi.core.pipeline import PublishPipeline
    from olligi.providers.ai_orchestrator import AIOrchestrator
    from olligi.providers.drive_client import GoogleDriveClient
    from olligi.providers.gas_client import GasWebAppClient
    from olligi.providers.meta_graph import MetaGraphClient
    from olligi.scheduler.cron_manager import CronManager

logger = logging.getLogger(__name__)

RENEW_TOKEN_BELOW_DAYS = 45  # 60일 토큰을 넉넉히 남았을 때 연장해, 앱을 한동안 꺼 두어도 만료되지 않게 한다


class AppContext:
    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or load_config()
        self.secrets = SecretStore()
        self.db = Database()
        self.job_repo = JobRepository(self.db)
        self.direct_repo = DirectPostRepository(self.db)
        self.log_repo = LogRepository(self.db)
        self.chrome = ChromeManager(self.config.chrome)

        self._meta_setup: MetaSetupAssistant | None = None
        self._gas_deploy: GasDeployAssistant | None = None
        self._drive_client: GoogleDriveClient | None = None
        self._scheduler: CronManager | None = None
        self.account_lock = threading.RLock()  # 토큰 자동 연장과 사용자의 연결 · 삭제가 겹치지 않게 한다

    @property
    def meta_setup(self) -> MetaSetupAssistant:
        if self._meta_setup is None:
            from olligi.browser.meta_setup import MetaSetupAssistant

            self._meta_setup = MetaSetupAssistant(self.chrome)
        return self._meta_setup

    @property
    def gas_deploy(self) -> GasDeployAssistant:
        if self._gas_deploy is None:
            from olligi.browser.gas_deploy import GasDeployAssistant

            self._gas_deploy = GasDeployAssistant(self.chrome)
        return self._gas_deploy

    @property
    def drive_client(self) -> GoogleDriveClient:
        if self._drive_client is None:
            from olligi.providers.drive_client import GoogleDriveClient

            self._drive_client = GoogleDriveClient(
                client_config_json=self.secrets.get(GOOGLE_OAUTH_CLIENT_JSON),
                token_json=self.secrets.get(GOOGLE_OAUTH_TOKEN_JSON),
            )
        return self._drive_client

    @property
    def drive_auth_failed(self) -> bool:
        """Drive 로그인이 만료 · 취소되어 다시 연결해야 하는지 (아직 접속한 적이 없으면 False)."""
        return self._drive_client is not None and self._drive_client.auth_failed

    def reset_drive_client(self) -> None:
        """Keyring의 Drive OAuth 값이 바뀐 뒤 다음 접근 때 새로 읽게 한다."""
        self._drive_client = None

    @property
    def scheduler(self) -> CronManager:
        if self._scheduler is None:
            from olligi.scheduler.cron_manager import CronManager

            self._scheduler = CronManager(
                schedule_config=self.config.schedule,
                on_publish_slot=self._on_scheduled_publish,
                on_prepare_slot=self._on_scheduled_prepare,
                on_token_check=self.check_tokens,
                on_direct_post=self._on_direct_post,
                on_missed=self._on_missed_job,
            )
        return self._scheduler

    def sync_direct_schedules(self) -> None:
        self._fail_missed_direct_posts()
        self.scheduler.sync_direct_posts(self.direct_repo.list_scheduled())

    def recover_direct_posts(self) -> None:
        """앱 시작 시: 게시 도중 꺼졌거나 꺼져 있는 동안 시각이 지난 직접 예약을 실패로 표시해 다시 올릴 수 있게 한다."""
        self.direct_repo.fail_interrupted(PUBLISH_UNKNOWN_MESSAGE)
        self._fail_missed_direct_posts()  # 스케줄러가 켜지지 않아도 놓친 건은 목록에 드러나야 한다

    def _fail_missed_direct_posts(self) -> None:
        # 1시간 이내로 늦은 건은 스케줄러가 유예 시간 안에 실행한다 (CronManager.sync_direct_posts)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        missed = self.direct_repo.fail_missed(
            cutoff, "예약 시각에 앱이 꺼져 있거나 일시정지되어 게시하지 못했습니다. 다시 예약하거나 지금 게시해 주세요."
        )
        if missed:
            self.log_repo.add("WARN", "DIRECT", f"예약 시각을 놓친 직접 예약 {missed}건을 실패로 표시했습니다.")

    def _on_missed_job(self, job_id: str) -> None:
        if job_id.startswith("direct_post_"):
            self._fail_missed_direct_posts()
        elif job_id.startswith("publish_"):
            slot = job_id.removeprefix("publish_").replace("_", ":")
            self.log_repo.add("WARN", "SCHEDULE", f"PC 절전 등으로 {slot} 정기 업로드를 건너뛰었습니다.")

    def get_active_account(self) -> AccountProfile:
        return self.config.get_active_account()

    def set_active_account(self, account_id: str) -> AccountProfile:
        acc = self.config.set_active_account(account_id)
        save_config(self.config)
        return acc

    def get_account_meta_credentials(self, account_id: str | None = None) -> dict[str, str]:
        acc_id = account_id or self.get_active_account().id
        acc = self.config.get_account(acc_id)
        token = self.secrets.get_account_secret(acc_id, "meta_token", fallback_global_key=META_LONG_LIVED_TOKEN) or ""
        ig_id = (
            self.secrets.get_account_secret(acc_id, "ig_user_id", fallback_global_key=META_IG_USER_ID)
            or (acc.ig_user_id if acc else "")
            or ""
        )
        app_id = (
            self.secrets.get_account_secret(acc_id, "app_id", fallback_global_key=META_APP_ID)
            or (acc.meta_app_id if acc else "")
            or ""
        )
        app_secret = self.secrets.get_account_secret(acc_id, "app_secret", fallback_global_key=META_APP_SECRET) or ""
        return {
            "account_id": acc_id,
            "access_token": token,
            "ig_user_id": ig_id,
            "app_id": app_id,
            "app_secret": app_secret,
        }

    def save_meta_credentials(
        self,
        token: str = "",
        ig_user_id: str = "",
        app_id: str = "",
        app_secret: str = "",
        account_id: str | None = None,
    ) -> None:
        """직접 입력한 Meta 값을 해당 계정(기본: 활성 계정)에 저장한다. 빈 값은 기존 값을 유지한다."""
        acc = self.config.get_account(account_id or "") or self.get_active_account()
        with self.account_lock:
            for field, value in (
                ("meta_token", token),
                ("ig_user_id", ig_user_id),
                ("app_id", app_id),
                ("app_secret", app_secret),
            ):
                if value.strip():
                    self.secrets.set_account_secret(acc.id, field, value.strip())
            if token.strip():
                acc.token_expires_at = ""  # 새 토큰의 만료일은 다음 확인 때 갱신하면서 알게 된다
            if ig_user_id.strip():
                acc.ig_user_id = ig_user_id.strip()

    def delete_account(self, account_id: str) -> None:
        """계정과 저장된 Meta 값을 지운다."""
        with self.account_lock:
            self.secrets.delete_account_secrets(account_id)
            if account_id == "default":  # 예전 버전이 공용 키에 저장한 값은 default 계정이 이어서 쓴다
                for key in (META_LONG_LIVED_TOKEN, META_IG_USER_ID, META_APP_ID, META_APP_SECRET):
                    self.secrets.delete(key)
            self.config.remove_account(account_id)

    def save_config(self) -> None:
        save_config(self.config)
        self.chrome.config = self.config.chrome
        if self._scheduler is not None:
            self._scheduler.reload(self.config.schedule)
            self.sync_direct_schedules()

    def build_ai_orchestrator(self) -> AIOrchestrator:
        from olligi.browser.claude_web import ClaudeWebProvider
        from olligi.browser.gemini_web import GeminiWebProvider
        from olligi.providers.ai_orchestrator import AIOrchestrator
        from olligi.providers.claude_api import ClaudeAPIProvider
        from olligi.providers.gemini_api import GeminiAPIProvider

        gemini_api = GeminiAPIProvider(
            api_key=self.secrets.get(GEMINI_API_KEY),
            text_model=self.config.ai.gemini_text_model,
            image_model=self.config.ai.gemini_image_model,
        )
        claude_api = ClaudeAPIProvider(
            api_key=self.secrets.get(CLAUDE_API_KEY),
            text_model=self.config.ai.claude_text_model,
        )
        gemini_web = GeminiWebProvider(
            chrome=self.chrome,
            timeout_seconds=self.config.chrome.timeout_seconds,
        )
        claude_web = ClaudeWebProvider(
            chrome=self.chrome,
            timeout_seconds=self.config.chrome.timeout_seconds,
        )
        return AIOrchestrator(
            text_providers={
                "gemini_api": gemini_api,
                "claude_api": claude_api,
                "gemini_web": gemini_web,
                "claude_web": claude_web,
            },
            image_providers={
                "gemini_api": gemini_api,
                "gemini_web": gemini_web,
            },
            text_order=self.config.ai.text_provider_order,
            image_order=self.config.ai.image_provider_order,
        )

    def build_meta_client(self, account_id: str | None = None) -> MetaGraphClient:
        from olligi.providers.meta_graph import MetaGraphClient

        creds = self.get_account_meta_credentials(account_id)
        return MetaGraphClient(
            access_token=creds["access_token"],
            ig_user_id=creds["ig_user_id"],
            api_version=self.config.instagram.graph_api_version,
        )

    def build_gas_client(self) -> GasWebAppClient:
        from olligi.providers.gas_client import GasWebAppClient

        return GasWebAppClient(
            web_app_url=self.config.gas.web_app_url,
            hmac_secret=self.secrets.get(GAS_HMAC_SECRET) or "",
        )

    def build_pipeline(self, account_id: str | None = None) -> PublishPipeline:
        from olligi.core.pipeline import PublishPipeline

        acc = self.config.get_account(account_id) if account_id else self.get_active_account()
        target_id = acc.id if acc else self.get_active_account().id
        cfg = self.config.model_copy(deep=True)
        if acc:
            cfg.instagram.target_username = acc.username.lstrip("@")
            if acc.queue_folder_name:
                cfg.drive.queue_folder_name = acc.queue_folder_name
                cfg.drive.queue_folder_id = ""  # 공용 폴더 ID가 남아 있으면 전용 폴더 이름이 무시된다
            if acc.queue_folder_id:
                cfg.drive.queue_folder_id = acc.queue_folder_id
            cfg.template.watermark_text = acc.watermark_text
            if acc.brand_tone:
                cfg.ai.brand_tone = acc.brand_tone
        return PublishPipeline(
            config=cfg,
            drive_client=self.drive_client,
            ai_orchestrator=self.build_ai_orchestrator(),
            meta_client_factory=lambda aid=None: self.build_meta_client(aid or target_id),
            job_repo=self.job_repo,
            log_repo=self.log_repo,
            direct_post_repo=self.direct_repo,
            s3_access_key=self.secrets.get(S3_ACCESS_KEY_ID),
            s3_secret_key=self.secrets.get(S3_SECRET_ACCESS_KEY),
        )

    def build_direct_pipeline(self, post_id: int) -> PublishPipeline:
        """직접 작성 게시물을 올릴 계정(현재 활성 계정이 아닐 수 있음)의 설정으로 파이프라인을 만든다."""
        post = self.direct_repo.get(post_id) or {}
        return self.build_pipeline(str(post.get("account_id") or "default"))

    def _on_direct_post(self, post_id: int) -> None:
        self.log_repo.add("INFO", "DIRECT", f"직접 예약 게시 실행 시작 (id={post_id})")
        try:
            self.build_direct_pipeline(post_id).publish_direct_post(
                post_id, expected_status=DirectPostStatus.SCHEDULED.value
            )
        except Exception as exc:
            self.log_repo.add("ERROR", "DIRECT", f"직접 예약 게시 오류 (id={post_id}): {exc}")

    def _on_scheduled_publish(self, slot_id: str) -> None:
        self.log_repo.add("INFO", "SCHEDULE", f"예약 게시 슬롯 시작 ({slot_id})")
        try:
            pipeline = self.build_pipeline()
            pipeline.run_scheduled_slot(slot_label=slot_id, dry_run=False)
        except Exception as exc:
            self.log_repo.add("ERROR", "SCHEDULE", f"예약 게시 오류 ({slot_id}): {exc}")

    def _on_scheduled_prepare(self, slot_id: str) -> None:
        self.log_repo.add("INFO", "SCHEDULE", f"예약 사전 준비 시작 ({slot_id})")
        try:
            pipeline = self.build_pipeline()
            pipeline.run_scheduled_slot(slot_label=slot_id, dry_run=True)
        except Exception as exc:
            self.log_repo.add("WARN", "SCHEDULE", f"사전 준비 건너뜀 ({slot_id}): {exc}")

    @staticmethod
    def token_days_left(acc: AccountProfile) -> int | None:
        """Meta 토큰 남은 일수. 만료일을 모르거나 만료되지 않는 토큰이면 None."""
        try:
            exp = datetime.fromisoformat(acc.token_expires_at.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (exp - datetime.now(timezone.utc)).days

    def check_tokens(self) -> None:
        """모든 계정의 Meta 토큰을 만료 전에 자동으로 연장하고, 연장하지 못해 곧 만료되면 로그로 알린다."""
        renewed = False
        for acc in list(self.config.accounts):
            if acc.token_expires_at == TOKEN_NEVER_EXPIRES:
                continue
            days = self.token_days_left(acc)
            if days is not None and days >= RENEW_TOKEN_BELOW_DAYS:
                continue
            creds = self.get_account_meta_credentials(acc.id)
            if not creds["access_token"]:
                continue
            try:
                if self._renew_token(acc, creds):
                    renewed = True
                    continue
            except Exception as exc:
                logger.warning("토큰 자동 갱신 실패 (@%s): %s", acc.username, exc)
            if days is None:
                continue
            if days < 0:
                self.log_repo.add("ERROR", "TOKEN", f"@{acc.username} 토큰이 만료되었습니다. 계정을 다시 연결해 주세요.")
            elif days <= max(self.config.notifications.token_expiry_warn_days, default=7):
                self.log_repo.add(
                    "WARN", "TOKEN", f"@{acc.username} 토큰 만료 D-{days}입니다. 자동 갱신하지 못했으니 다시 연결해 주세요."
                )
        if renewed:
            save_config(self.config)

    def _renew_token(self, acc: AccountProfile, creds: dict[str, str]) -> bool:
        """토큰을 1회 연장한다. Facebook 토큰은 App ID · Secret이 있어야 한다."""
        client = self.build_meta_client(acc.id)
        client.max_retries = 1  # 실패해도 다음 날 다시 시도하므로 여기서 오래 기다리지 않는다
        if client.is_ig_login:
            res = client.refresh_ig_long_lived_token()
        elif creds["app_id"] and creds["app_secret"]:
            res = client.exchange_long_lived_token(creds["app_id"], creds["app_secret"], creds["access_token"])
        else:
            return False
        token, seconds = str(res.get("access_token") or ""), int(res.get("expires_in") or 0)
        if not token or not seconds:
            return False
        old_days = self.token_days_left(acc)
        if old_days is not None and seconds // 86400 <= old_days:
            return False  # 새 토큰을 받았지만 만료일이 늘지 않음
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=seconds)
        with self.account_lock:
            stored = self.get_account_meta_credentials(acc.id)["access_token"]
            if self.config.get_account(acc.id) is not acc or stored != creds["access_token"]:
                return False  # 연장하는 동안 사용자가 다시 연결하거나 계정을 지웠다
            self.secrets.set_account_secret(acc.id, "meta_token", token)
            acc.token_expires_at = expires_at.isoformat()
        self.log_repo.add("INFO", "TOKEN", f"@{acc.username} 토큰을 자동으로 연장했습니다. (~{expires_at:%Y-%m-%d})")
        return True
