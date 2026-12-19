"""앱 전역 의존성 주입(DI) 컨테이너."""

from __future__ import annotations

from datetime import datetime, timezone

from olligi.browser.chrome_manager import ChromeManager
from olligi.browser.claude_web import ClaudeWebProvider
from olligi.browser.gas_deploy import GasDeployAssistant
from olligi.browser.gemini_web import GeminiWebProvider
from olligi.browser.meta_setup import MetaSetupAssistant
from olligi.core.config import AppConfig, load_config, save_config
from olligi.core.pipeline import PublishPipeline
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.providers.claude_api import ClaudeAPIProvider
from olligi.providers.drive_client import GoogleDriveClient
from olligi.providers.gas_client import GasWebAppClient
from olligi.providers.gemini_api import GeminiAPIProvider
from olligi.providers.meta_graph import MetaGraphClient
from olligi.scheduler.cron_manager import CronManager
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
    META_IG_USER_ID,
    META_LONG_LIVED_TOKEN,
    S3_ACCESS_KEY_ID,
    S3_SECRET_ACCESS_KEY,
    SecretStore,
)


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
        self.meta_setup = MetaSetupAssistant(self.chrome)
        self.gas_deploy = GasDeployAssistant(self.chrome)
        self.drive_client = GoogleDriveClient(
            client_config_json=self.secrets.get(GOOGLE_OAUTH_CLIENT_JSON),
            token_json=self.secrets.get(GOOGLE_OAUTH_TOKEN_JSON),
        )
        self.scheduler = CronManager(
            schedule_config=self.config.schedule,
            on_publish_slot=self._on_scheduled_publish,
            on_prepare_slot=self._on_scheduled_prepare,
            on_token_check=self._on_token_check,
            on_direct_post=self._on_direct_post,
        )

    def sync_direct_schedules(self) -> None:
        self.scheduler.sync_direct_posts(self.direct_repo.list_scheduled())

    def save_config(self) -> None:
        save_config(self.config)
        self.chrome.config = self.config.chrome
        self.scheduler.reload(self.config.schedule)
        self.sync_direct_schedules()

    def build_ai_orchestrator(self) -> AIOrchestrator:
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

    def build_meta_client(self) -> MetaGraphClient:
        token = self.secrets.get(META_LONG_LIVED_TOKEN) or ""
        ig_id = self.secrets.get(META_IG_USER_ID) or ""
        return MetaGraphClient(
            access_token=token,
            ig_user_id=ig_id,
            api_version=self.config.instagram.graph_api_version,
        )

    def build_gas_client(self) -> GasWebAppClient:
        return GasWebAppClient(
            web_app_url=self.config.gas.web_app_url,
            hmac_secret=self.secrets.get(GAS_HMAC_SECRET) or "",
        )

    def build_pipeline(self) -> PublishPipeline:
        return PublishPipeline(
            config=self.config,
            drive_client=self.drive_client,
            ai_orchestrator=self.build_ai_orchestrator(),
            meta_client_factory=self.build_meta_client,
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
                self.log_repo.add("ERROR", "TOKEN", "Meta 액세스 토큰이 만료되었습니다. Chrome으로 갱신하세요.")
            elif days_left in self.config.notifications.token_expiry_warn_days:
                self.token_repo.upsert("meta_ig", status="EXPIRING_SOON")
                self.log_repo.add("WARN", "TOKEN", f"Meta 액세스 토큰 만료 D-{days_left}입니다.")
        except Exception:
            pass
