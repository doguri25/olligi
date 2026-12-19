"""Anthropic Claude API 프로바이더 (텍스트/멀티모달 캡션 생성)."""

from __future__ import annotations

import base64
import mimetypes

from olligi.core.models import CaptionRequest, CaptionResult, CaptionSource
from olligi.providers.base import ProviderUnavailableError
from olligi.providers.gemini_api import build_caption_prompt


class ClaudeAPIProvider:
    name = "claude_api"

    def __init__(
        self,
        api_key: str | None,
        text_model: str = "claude-sonnet-4-20250514",
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.text_model = text_model

    def is_available(self) -> bool:
        return bool(self.api_key)

    def generate_caption(self, req: CaptionRequest) -> CaptionResult:
        if not self.api_key:
            raise ProviderUnavailableError("Claude API 키가 등록되어 있지 않습니다.")
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderUnavailableError(f"anthropic 패키지 로드 실패: {exc}") from exc

        content_blocks: list[dict[str, object]] = []
        for img_path in req.image_paths[:4]:
            if img_path.exists() and img_path.is_file():
                mime = mimetypes.guess_type(img_path.name)[0] or "image/jpeg"
                if mime in ("image/jpeg", "image/png", "image/gif", "image/webp"):
                    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                    content_blocks.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": mime,
                                "data": b64,
                            },
                        }
                    )
        content_blocks.append({"type": "text", "text": build_caption_prompt(req)})

        try:
            client = anthropic.Anthropic(api_key=self.api_key)
            message = client.messages.create(
                model=self.text_model,
                max_tokens=1024,
                messages=[{"role": "user", "content": content_blocks}],
            )
            texts = [
                block.text for block in message.content if getattr(block, "type", None) == "text"
            ]
            combined = "\n".join(texts).strip()
            if not combined:
                raise ProviderUnavailableError("Claude API가 빈 응답을 반환했습니다.")
            return CaptionResult(text=combined, provider_used=CaptionSource.CLAUDE_API)
        except ProviderUnavailableError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(f"Claude API 캡션 생성 실패: {exc}") from exc
