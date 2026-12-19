"""AI 프로바이더 우선순위 체인 오케스트레이터 (API 우선 → Chrome 웹 Fallback)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Mapping

from PIL import Image, ImageDraw

from olligi.core.caption_rules import sanitize_and_validate_caption
from olligi.core.models import CaptionRequest, CaptionResult, CaptionSource
from olligi.providers.base import (
    BaseImageProvider,
    BaseTextProvider,
    ProviderUnavailableError,
    UserActionRequiredError,
)

logger = logging.getLogger(__name__)


def create_builtin_minimal_frame(width: int, height: int, out_path: Path) -> Path:
    """모든 AI 이미지 프로바이더 실패 시 사용하는 내장 투명 미니멀 프레임 PNG."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(frame)

    border = max(16, min(width, height) // 36)
    draw.rectangle(
        [border, border, width - border, height - border],
        outline=(255, 255, 255, 210),
        width=max(3, min(width, height) // 220),
    )
    # 하단 텍스트 가독성을 위한 은은한 그라데이션 스크림
    scrim_h = height // 4
    for i in range(scrim_h):
        alpha = int(135 * (i / max(1, scrim_h - 1)))
        y = height - scrim_h + i
        draw.line([(0, y), (width, y)], fill=(12, 16, 24, alpha))
    frame.save(out_path, format="PNG")
    return out_path


class AIOrchestrator:
    """텍스트/이미지 AI 프로바이더를 우선순위대로 시도하고 검증 후 반환한다."""

    def __init__(
        self,
        text_providers: Mapping[str, BaseTextProvider],
        image_providers: Mapping[str, BaseImageProvider],
        text_order: list[str],
        image_order: list[str],
    ) -> None:
        self.text_providers = dict(text_providers)
        self.image_providers = dict(image_providers)
        self.text_order = list(text_order)
        self.image_order = list(image_order)

    def generate_caption(self, req: CaptionRequest) -> CaptionResult:
        errors: list[str] = []
        for name in self.text_order:
            provider = self.text_providers.get(name)
            if not provider:
                continue
            try:
                if not provider.is_available():
                    errors.append(f"{name}: unavailable")
                    continue
                logger.info("캡션 생성 시도: %s", name)
                res = provider.generate_caption(req)
                validated = sanitize_and_validate_caption(
                    res.text,
                    fixed_hashtags=req.fixed_hashtags,
                    footer_text=req.footer_text,
                    max_length=req.max_length,
                    max_hashtags=req.max_hashtags,
                )
                return CaptionResult(
                    text=validated,
                    provider_used=CaptionSource(res.provider_used),
                    title_overlay=res.title_overlay,
                    slide_captions=res.slide_captions,
                )
            except UserActionRequiredError:
                # CAPTCHA / 로그인 만료는 즉시 상위로 전달해 안전 일시정지
                raise
            except Exception as exc:
                logger.warning("AI 프로바이더 %s 실패, 다음 후보로 전환: %s", name, exc)
                errors.append(f"{name}: {exc}")

        raise ProviderUnavailableError(
            "사용 가능한 AI 캡션 프로바이더가 없습니다. (" + "; ".join(errors) + ")"
        )

    def generate_template(
        self,
        prompt: str,
        width: int,
        height: int,
        out_path: Path,
        allow_builtin_fallback: bool = True,
    ) -> tuple[Path, bool]:
        """템플릿 이미지를 생성한다. 반환값: (파일경로, ai_generated_여부)."""
        errors: list[str] = []
        for name in self.image_order:
            provider = self.image_providers.get(name)
            if not provider:
                continue
            try:
                if not provider.is_available():
                    errors.append(f"{name}: unavailable")
                    continue
                logger.info("AI 템플릿 생성 시도: %s", name)
                path = provider.generate_template(prompt, width, height, out_path)
                return path, True
            except UserActionRequiredError:
                raise
            except Exception as exc:
                logger.warning("이미지 프로바이더 %s 실패: %s", name, exc)
                errors.append(f"{name}: {exc}")

        if allow_builtin_fallback:
            logger.info("AI 템플릿 생성 불가로 내장 미니멀 프레임 사용: %s", "; ".join(errors))
            return create_builtin_minimal_frame(width, height, out_path), False

        raise ProviderUnavailableError(
            "사용 가능한 AI 이미지 생성 프로바이더가 없습니다. (" + "; ".join(errors) + ")"
        )
