"""Pydantic v2 설정 스키마 및 로드/저장 유틸리티."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from olligi.core.models import (
    BatchLimitMode,
    ChromeMode,
    ComposeMode,
    HostingStrategy,
    QueueSort,
)


def get_app_home() -> Path:
    """앱 데이터 루트 디렉터리를 반환한다 (테스트 시 OLLIGI_HOME으로 오버라이드 가능)."""
    env_home = os.environ.get("OLLIGI_HOME")
    if env_home:
        home = Path(env_home).expanduser()
    else:
        home = Path.home() / ".olligi"
    home.mkdir(parents=True, exist_ok=True)
    return home


def get_config_path() -> Path:
    return get_app_home() / "config.json"


def get_db_path() -> Path:
    return get_app_home() / "olligi.db"


def get_logs_dir() -> Path:
    path = get_app_home() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_work_dir() -> Path:
    path = get_app_home() / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_default_chrome_profile_dir() -> Path:
    path = get_app_home() / "chrome-profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_builtin_browsers_dir() -> Path:
    path = get_app_home() / "browsers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_builtin_profile_dir() -> Path:
    path = get_app_home() / "playwright-chromium"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_direct_posts_dir() -> Path:
    path = get_app_home() / "direct_posts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_updates_dir() -> Path:
    path = get_app_home() / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


TOKEN_NEVER_EXPIRES = "never"  # AccountProfile.token_expires_at: 만료일이 없는 Page 토큰


class InstagramConfig(BaseModel):
    target_username: str = "eueuruaa"
    graph_api_version: str = "v21.0"
    enabled_media_types: list[str] = Field(default_factory=lambda: ["IMAGE", "CAROUSEL"])
    reels_enabled: bool = False
    over_ten_images_policy: Literal["TRUNCATE_TO_10", "SKIP_AND_ALERT"] = "TRUNCATE_TO_10"


class AccountProfile(BaseModel):
    """개별 인스타그램·메타 계정 프로필 (민감 토큰/시크릿은 OS Keyring에 acc:{id}:*로 분리 저장)."""

    id: str
    label: str = ""
    username: str
    ig_user_id: str = ""
    page_id: str = ""
    page_name: str = ""
    meta_app_id: str = ""
    queue_folder_name: str = ""
    queue_folder_id: str = ""
    watermark_text: str = ""
    brand_tone: str = ""
    token_expires_at: str = ""

    def display_label(self) -> str:
        uname = self.username.lstrip("@")
        if self.label and self.label != uname:
            return f"@{uname} ({self.label})"
        return f"@{uname}"


class DriveConfig(BaseModel):
    queue_folder_name: str = "올리기도우미_대기열"
    queue_folder_id: str = ""
    templates_folder_name: str = "올리기도우미_템플릿"
    templates_folder_id: str = ""
    staging_folder_name: str = "올리기도우미_임시게시"
    staging_folder_id: str = ""
    completed_suffix: str = "_완료"
    ignore_suffix: str = "_보류"
    failed_suffix: str = "_오류"
    mark_failed_suffix: bool = False
    save_rendered_backup: bool = True
    save_ai_caption_file: bool = True


class ScheduleConfig(BaseModel):
    enabled: bool = True
    timezone: str = "Asia/Seoul"
    times: list[str] = Field(default_factory=lambda: ["12:00", "18:00", "21:00"])
    active_days: list[str] = Field(
        default_factory=lambda: ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
    )
    batch_limit_mode: BatchLimitMode = BatchLimitMode.COUNT
    batch_limit_count: int = Field(default=1, ge=1, le=50)
    queue_sort: QueueSort = QueueSort.FIFO
    prepare_minutes_before: int = Field(default=15, ge=0, le=60)


class AIConfig(BaseModel):
    text_provider_order: list[str] = Field(
        default_factory=lambda: ["gemini_api", "claude_api", "gemini_web", "claude_web"]
    )
    image_provider_order: list[str] = Field(
        default_factory=lambda: ["gemini_api", "gemini_web"]
    )
    gemini_text_model: str = "gemini-2.5-flash"
    gemini_image_model: str = "imagen-3.0-generate-002"
    claude_text_model: str = "claude-sonnet-4-20250514"
    txt_post_process: Literal["AS_IS", "ENRICH_HASHTAGS", "REWRITE_TONE"] = "AS_IS"
    language: str = "ko"
    brand_tone: str = "담백하고 친근한 어조, 이모지 1~3개, 과장 금지"
    fixed_hashtags: list[str] = Field(default_factory=list)
    footer_text: str = ""
    auto_save_ai_template_to_shared: bool = False


class TemplateConfig(BaseModel):
    compose_mode: ComposeMode = ComposeMode.MODE_1
    aspect_ratio: Literal["4:5", "1:1", "1.91:1", "AUTO"] = "4:5"
    enable_text_overlay: bool = True
    font_family: str = "auto"
    custom_font_path: str = ""
    watermark_text: str = "@eueuruaa"
    watermark_position: Literal["bottom_right", "bottom_left", "top_right", "top_left"] = (
        "bottom_right"
    )
    watermark_opacity: float = Field(default=0.75, ge=0.0, le=1.0)
    mode3_padding_style: Literal["BLUR", "SOLID_WHITE", "SOLID_BLACK", "CROP"] = "BLUR"
    jpeg_quality: int = Field(default=92, ge=60, le=98)


class MediaHostingConfig(BaseModel):
    strategy: HostingStrategy = HostingStrategy.DRIVE_TEMP_PUBLIC
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_region: str = "auto"
    s3_public_base_url: str = ""
    s3_prefix: str = "olligi-temp"
    verify_public_url: bool = True


class ChromeConfig(BaseModel):
    mode: ChromeMode = ChromeMode.BUILTIN_CHROMIUM
    executable_path: str = ""
    profile_dir: str = ""
    debug_port: int = Field(default=9222, ge=1024, le=65535)
    headless_for_web_ai: bool = False
    timeout_seconds: int = Field(default=120, ge=15, le=600)


class GasConfig(BaseModel):
    enabled: bool = True
    web_app_url: str = ""
    backup_trigger_interval_min: int = Field(default=15, ge=5, le=60)
    prefer_gas_publish: bool = False


class NotificationsConfig(BaseModel):
    os_notify_on_success: bool = True
    os_notify_on_failure: bool = True
    token_expiry_warn_days: list[int] = Field(default_factory=lambda: [7, 3, 1])


class UIConfig(BaseModel):
    minimize_to_tray_on_close: bool = True
    launch_at_login: bool = False
    onboarding_completed: bool = False
    theme: Literal["light", "dark"] = "light"


class UpdateConfig(BaseModel):
    auto_check_on_startup: bool = True
    auto_install_on_quit: bool = True
    skipped_version: str = ""
    last_checked_at: str = ""
    pending_installer_path: str = ""
    pending_version: str = ""
    install_attempted_version: str = ""


CONFIG_VERSION = "1.3"


class AppConfig(BaseModel):
    version: str = CONFIG_VERSION
    active_account_id: str = ""
    accounts: list[AccountProfile] = Field(default_factory=list)
    instagram: InstagramConfig = Field(default_factory=InstagramConfig)
    drive: DriveConfig = Field(default_factory=DriveConfig)
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    template: TemplateConfig = Field(default_factory=TemplateConfig)
    media_hosting: MediaHostingConfig = Field(default_factory=MediaHostingConfig)
    chrome: ChromeConfig = Field(default_factory=ChromeConfig)
    gas: GasConfig = Field(default_factory=GasConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    updates: UpdateConfig = Field(default_factory=UpdateConfig)

    def ensure_default_account(self) -> AccountProfile:
        if not self.accounts:
            uname = self.instagram.target_username.strip().lstrip("@") or "eueuruaa"
            default = AccountProfile(id="default", username=uname, label="기본", watermark_text=f"@{uname}")
            self.accounts.append(default)
            self.active_account_id = "default"
            return default
        if not any(a.id == self.active_account_id for a in self.accounts):
            self.active_account_id = self.accounts[0].id
        return self.get_active_account()

    def get_account(self, account_id: str) -> AccountProfile | None:
        for acc in self.accounts:
            if acc.id == account_id:
                return acc
        return None

    def get_active_account(self) -> AccountProfile:
        if not self.accounts:
            return self.ensure_default_account()
        found = self.get_account(self.active_account_id)
        if found:
            return found
        self.active_account_id = self.accounts[0].id
        return self.accounts[0]

    def upsert_account(self, profile: AccountProfile, set_active: bool = True) -> AccountProfile:
        profile.username = profile.username.strip().lstrip("@")
        for idx, existing in enumerate(self.accounts):
            if existing.id == profile.id or (
                profile.ig_user_id and existing.ig_user_id and existing.ig_user_id == profile.ig_user_id
            ):
                profile.id = existing.id
                self.accounts[idx] = profile
                if set_active:
                    self.set_active_account(profile.id)
                return profile
        self.accounts.append(profile)
        if set_active:
            self.set_active_account(profile.id)
        return profile

    def set_active_account(self, account_id: str) -> AccountProfile:
        acc = self.get_account(account_id)
        if not acc:
            acc = self.ensure_default_account()
        self.active_account_id = acc.id
        self.instagram.target_username = acc.username.lstrip("@")
        return acc

    def remove_account(self, account_id: str) -> bool:
        before = len(self.accounts)
        self.accounts = [a for a in self.accounts if a.id != account_id]
        if len(self.accounts) == before:
            return False
        if not self.accounts:
            self.ensure_default_account()
        elif self.active_account_id == account_id:
            self.set_active_account(self.accounts[0].id)
        return True


def _move_shared_values_to_accounts(cfg: AppConfig) -> None:
    """1.2까지 공용 칸에만 저장하던 계정명 · 워터마크를 계정별 값으로 한 번만 옮긴다."""
    first = cfg.accounts[0]
    if len(cfg.accounts) == 1 and first.id == "default" and not first.ig_user_id:
        first.username = cfg.instagram.target_username.strip().lstrip("@") or first.username
    shared = cfg.template.watermark_text
    placeholder = TemplateConfig.model_fields["watermark_text"].default
    resolved: dict[str, str] = {}
    for acc in cfg.accounts:
        others = {w for a in cfg.accounts if a.id != acc.id for w in (a.watermark_text, f"@{a.username}")}
        inherited = f"@{acc.username}" if shared and shared in others | {placeholder} else shared
        resolved[acc.id] = acc.watermark_text or inherited
    for acc in cfg.accounts:
        acc.watermark_text = resolved[acc.id]
    cfg.version = CONFIG_VERSION


def load_config(path: Path | None = None) -> AppConfig:
    """config.json을 로드하고 없으면 기본값을 반환한다."""
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        cfg = AppConfig()
        cfg.ensure_default_account()
        return cfg
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg = AppConfig.model_validate(raw)
    had_accounts = bool(cfg.accounts)
    cfg.ensure_default_account()
    if raw.get("version") != CONFIG_VERSION:
        if not had_accounts:
            cfg.accounts[0].watermark_text = ""  # 방금 만든 계정의 초기값 대신 공용 값을 옮긴다
        _move_shared_values_to_accounts(cfg)
    return cfg


_SAVE_LOCK = threading.Lock()


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """원자적 파일 쓰기로 config.json을 저장한다."""
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with _SAVE_LOCK:  # 토큰 확인 스레드가 먼저 읽은 옛 값으로 방금 저장한 설정을 덮지 않게 한다
        return _write_config(config, cfg_path)


def _write_config(config: AppConfig, cfg_path: Path) -> Path:
    payload = json.dumps(config.model_dump(mode="json"), ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix="olligi_cfg_", suffix=".tmp", dir=str(cfg_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.write("\n")
        os.replace(tmp_name, cfg_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return cfg_path
