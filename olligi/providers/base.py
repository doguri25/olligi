"""프로바이더 공통 인터페이스 및 예외 클래스."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from olligi.core.models import CaptionRequest, CaptionResult


PUBLISH_UNKNOWN = "PUBLISH_UNKNOWN"
PUBLISH_UNKNOWN_MESSAGE = (
    "게시 결과를 확인하지 못했습니다. 인스타그램에 올라갔는지 확인하고, 올라가지 않았을 때만 다시 올려 주세요."
)


class OlligiError(Exception):
    """올리기도우미 기본 예외."""


class ProviderUnavailableError(OlligiError):
    """프로바이더(API 키 없음, 할당량 초과 등)를 사용할 수 없을 때 발생."""


class UserActionRequiredError(OlligiError):
    """CAPTCHA, 2FA, 로그인 만료 등 사용자 직접 확인이 필요할 때 발생."""

    def __init__(self, message: str, url: str = "", reason: str = "USER_ACTION") -> None:
        super().__init__(message)
        self.url = url
        self.reason = reason


class TokenExpiredError(OlligiError):
    """Meta Graph API 액세스 토큰 만료/무효 (코드 190)."""


class RateLimitError(OlligiError):
    """외부 API Rate Limit 초과."""


class MediaHostError(OlligiError):
    """임시 공개 이미지/동영상 호스팅 또는 URL 검증 실패."""


class BaseTextProvider(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def generate_caption(self, req: CaptionRequest) -> CaptionResult: ...


class BaseImageProvider(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def generate_template(self, prompt: str, width: int, height: int, out_path: Path) -> Path: ...
