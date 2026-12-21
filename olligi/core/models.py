"""도메인 모델 및 열거형 정의."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class JobStatus(StrEnum):
    PENDING = "PENDING"
    PREPARING = "PREPARING"
    READY = "READY"
    PUBLISHING = "PUBLISHING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PAUSED = "PAUSED"


class MediaType(StrEnum):
    IMAGE = "IMAGE"
    CAROUSEL = "CAROUSEL"
    REELS = "REELS"


class ComposeMode(StrEnum):
    MODE_1 = "MODE_1"  # PNG 프레임/오버레이 + 텍스트 합성 (기본)
    MODE_2 = "MODE_2"  # 카드뉴스형 레이아웃
    MODE_3 = "MODE_3"  # 비율 보정 + 워터마크 단순 합성


class CaptionSource(StrEnum):
    TXT_FILE = "TXT_FILE"
    GEMINI_API = "GEMINI_API"
    CLAUDE_API = "CLAUDE_API"
    GEMINI_WEB = "GEMINI_WEB"
    CLAUDE_WEB = "CLAUDE_WEB"


class TemplateSource(StrEnum):
    FOLDER = "FOLDER"
    SHARED_RULE = "SHARED_RULE"
    SHARED_DEFAULT = "SHARED_DEFAULT"
    SHARED_FALLBACK = "SHARED_FALLBACK"
    AI_GENERATED = "AI_GENERATED"
    BUILTIN = "BUILTIN"


class QueueSort(StrEnum):
    FIFO = "FIFO"
    NAME_ASC = "NAME_ASC"
    LIFO = "LIFO"


class BatchLimitMode(StrEnum):
    COUNT = "COUNT"
    ALL = "ALL"


class ChromeMode(StrEnum):
    BUILTIN_CHROMIUM = "BUILTIN_CHROMIUM"
    DEDICATED_PROFILE = "DEDICATED_PROFILE"
    ATTACH_PORT = "ATTACH_PORT"
    REAL_CHROME = "REAL_CHROME"  # 사용자가 쓰는 Chrome(기본 프로필)에 chrome://inspect 원격 디버깅으로 연결


class DirectPostStatus(StrEnum):
    DRAFT = "DRAFT"
    SCHEDULED = "SCHEDULED"
    PUBLISHING = "PUBLISHING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class HostingStrategy(StrEnum):
    DRIVE_TEMP_PUBLIC = "DRIVE_TEMP_PUBLIC"
    S3_COMPATIBLE = "S3_COMPATIBLE"


@dataclass
class DriveFile:
    id: str
    name: str
    mime_type: str
    size: int = 0
    created_time: str = ""
    modified_time: str = ""
    parents: list[str] = field(default_factory=list)


@dataclass
class DriveFolder:
    id: str
    name: str
    created_time: str = ""
    modified_time: str = ""
    app_properties: dict[str, str] = field(default_factory=dict)


@dataclass
class CaptionRequest:
    folder_name: str
    image_paths: list[Path]
    base_text: str | None = None
    language: str = "ko"
    tone_prompt: str = ""
    fixed_hashtags: list[str] = field(default_factory=list)
    footer_text: str = ""
    max_length: int = 2200
    max_hashtags: int = 30
    post_process_mode: str = "AS_IS"  # AS_IS | ENRICH_HASHTAGS | REWRITE_TONE


@dataclass
class CaptionResult:
    text: str
    provider_used: CaptionSource
    title_overlay: str | None = None
    slide_captions: list[str] = field(default_factory=list)


@dataclass
class TemplateMatch:
    path: Path
    source: TemplateSource
    aspect_ratio: str = "4:5"
    rule_name: str | None = None


@dataclass
class RenderedAsset:
    sort_index: int
    source_path: Path
    rendered_path: Path
    mime_type: str = "image/jpeg"
    width: int = 1080
    height: int = 1350
    file_size: int = 0
    drive_file_id: str | None = None
    public_url: str | None = None
    storage_key: str | None = None


@dataclass
class PublishResult:
    ig_media_id: str
    media_type: MediaType
    permalink: str | None = None
    creation_id: str | None = None
    published_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat())


@dataclass
class PipelineReport:
    folder_id: str
    folder_name: str
    status: JobStatus
    media_type: MediaType | None = None
    caption_source: CaptionSource | None = None
    template_source: TemplateSource | None = None
    ig_media_id: str | None = None
    renamed_to: str | None = None
    dry_run: bool = False
    message: str = ""
    rendered_paths: list[Path] = field(default_factory=list)
    caption_text: str = ""
