"""앱 전역 의존성 주입(DI) 컨테이너 — 빠른 첫 실행을 위해 무거운 모듈은 지연 임포트."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from olligi.browser.chrome_manager import ChromeManager
from olligi.core.config import AccountProfile, AppConfig, load_config, save_config
from olligi.storage.database import Database
from olligi.storage.repositories import (
    DirectPostRepository,
    JobRepository,
    LogRepository,
    TokenStateRepository,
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


class AppContext:
    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or load_config()
        self.secrets = SecretStore()
        self.db = Database()
        self.job_repo = JobRepository(self.db)
        self.direct_repo = DirectPostRepository(self.db)
        self.log_repo = LogRepository(self.db)
        self.token_repo = TokenStateRepository(self.db)
        self.chrome = ChromeManager(self.config.chrome)

        self._meta_setup: MetaSetupAssistant | None = None
        self._gas_deploy: GasDeployAssistant | None = None
        self._drive_client: GoogleDriveClient | None = None
        self._scheduler: CronManager | None = None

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
                on_token_check=self._on_token_check,
                on_direct_post=self._on_direct_post,
            )
        return self._scheduler

    def sync_direct_schedules(self) -> None:
        self.scheduler.sync_direct_posts(self.direct_repo.list_scheduled())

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
            if acc.queue_folder_id:
                cfg.drive.queue_folder_id = acc.queue_folder_id
            if acc.watermark_text:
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

    def _on_direct_post(self, post_id: int) -> None:
        self.log_repo.add("INFO", "DIRECT", f"직접 예약 게시 실행 시작 (id={post_id})")
        try:
            self.build_pipeline().publish_direct_post(post_id, dry_run=False)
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

    def _on_token_check(self) -> None:
        state = self.token_repo.get("meta_ig")
        if not state or not state.get("expires_at"):
            return
        try:
            exp = datetime.fromisoformat(state["expires_at"].replace("Z", "+00:00"))
            days_left = (exp - datetime.now(timezone.utc)).days
            if days_left <= 0:
                self.token_repo.upsert("meta_ig", status="EXPIRED")
                self.log_repo.add("ERROR", "TOKEN", "Meta 액세스 토큰이 만료되었습니다. 브라우저로 갱신하세요.")
            elif days_left in self.config.notifications.token_expiry_warn_days:
                self.token_repo.upsert("meta_ig", status="EXPIRING_SOON")
                self.log_repo.add("WARN", "TOKEN", f"Meta 액세스 토큰 만료 D-{days_left}입니다.")
        except Exception:
            pass
