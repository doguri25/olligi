"""Google Gemini API 프로바이더 (텍스트/멀티모달 캡션 + 이미지 템플릿 생성)."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from olligi.core.models import CaptionRequest, CaptionResult, CaptionSource
from olligi.providers.base import ProviderUnavailableError


def build_caption_prompt(req: CaptionRequest) -> str:
    mode_instruction = {
        "AS_IS": "원문 의미를 유지해 인스타그램 게시물에 어울리는 캡션을 작성하세요.",
        "ENRICH_HASHTAGS": "아래 원문을 유지하면서 어울리는 해시태그 8~15개를 마지막 줄에 추가하세요.",
        "REWRITE_TONE": "아래 원문의 핵심 정보를 유지하면서 지정한 어조로 자연스럽게 다듬으세요.",
    }.get(req.post_process_mode, "인스타그램 게시물 캡션을 작성하세요.")

    parts = [
        f"당신은 인스타그램 계정 운영 도우미입니다. 언어: {req.language}.",
        f"폴더명(주제 힌트): {req.folder_name}",
        f"어조 지침: {req.tone_prompt or '담백하고 친근한 어조, 이모지 1~3개'}",
        mode_instruction,
        "규칙: 마크다운(**, ##)을 쓰지 말고, 본문+해시태그만 순수 텍스트로 출력하세요. "
        f"총 길이 {req.max_length}자 이하, 해시태그 {req.max_hashtags}개 이하로 제한하세요.",
    ]
    if req.base_text:
        parts.append(f"[원문]\n{req.base_text}")
    if req.fixed_hashtags:
        parts.append(f"반드시 포함할 해시태그: {' '.join(req.fixed_hashtags)}")
    if req.footer_text:
        parts.append(f"참고 꼬리말: {req.footer_text}")
    return "\n\n".join(parts)


class GeminiAPIProvider:
    name = "gemini_api"

    def __init__(
        self,
        api_key: str | None,
        text_model: str = "gemini-2.5-flash",
        image_model: str = "imagen-3.0-generate-002",
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.text_model = text_model
        self.image_model = image_model

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _client(self):
        if not self.api_key:
            raise ProviderUnavailableError("Gemini API 키가 등록되어 있지 않습니다.")
        try:
            from google import genai
        except ImportError as exc:
            raise ProviderUnavailableError(f"google-genai 패키지 로드 실패: {exc}") from exc
        return genai.Client(api_key=self.api_key)

    def generate_caption(self, req: CaptionRequest) -> CaptionResult:
        client = self._client()
        from google.genai import types

        contents: list[object] = [build_caption_prompt(req)]
        for img_path in req.image_paths[:4]:
            if img_path.exists() and img_path.is_file():
                mime = mimetypes.guess_type(img_path.name)[0] or "image/jpeg"
                if mime.startswith("image/"):
                    contents.append(
                        types.Part.from_bytes(data=img_path.read_bytes(), mime_type=mime)
                    )
        try:
            response = client.models.generate_content(
                model=self.text_model,
                contents=contents,
            )
            text = (getattr(response, "text", None) or "").strip()
            if not text:
                raise ProviderUnavailableError("Gemini API가 빈 응답을 반환했습니다.")
            return CaptionResult(text=text, provider_used=CaptionSource.GEMINI_API)
        except ProviderUnavailableError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(f"Gemini API 캡션 생성 실패: {exc}") from exc

    def generate_template(self, prompt: str, width: int, height: int, out_path: Path) -> Path:
        client = self._client()
        aspect = "3:4" if height > width else ("1:1" if height == width else "16:9")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            from google.genai import types

            result = client.models.generate_images(
                model=self.image_model,
                prompt=prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    aspect_ratio=aspect,
                    output_mime_type="image/png",
                ),
            )
            generated_images = getattr(result, "generated_images", None) or []
            if not generated_images:
                raise ProviderUnavailableError("Gemini 이미지 생성 결과가 비어 있습니다.")
            img_bytes = generated_images[0].image.image_bytes
            out_path.write_bytes(img_bytes)
            return out_path
        except ProviderUnavailableError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(f"Gemini API 템플릿 생성 실패: {exc}") from exc
