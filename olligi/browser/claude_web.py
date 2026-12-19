"""로그인된 Chrome CDP를 통한 Claude 웹(claude.ai) 캡션 생성 어댑터."""

from __future__ import annotations

import time
from typing import Any

from olligi.browser.chrome_manager import ChromeManager, detect_chrome_executable
from olligi.browser.gemini_web import _first_visible, _wait_stable_text
from olligi.browser.safety_guard import SafetyGuard, load_selectors
from olligi.core.models import CaptionRequest, CaptionResult, CaptionSource
from olligi.providers.base import ProviderUnavailableError
from olligi.providers.gemini_api import build_caption_prompt


class ClaudeWebProvider:
    name = "claude_web"

    def __init__(self, chrome: ChromeManager, timeout_seconds: int = 120) -> None:
        self.chrome = chrome
        self.timeout_seconds = timeout_seconds
        self.selectors = load_selectors()
        self.guard = SafetyGuard(self.selectors)

    def is_available(self) -> bool:
        return self.chrome.is_cdp_alive() or bool(
            detect_chrome_executable(self.chrome.config.executable_path)
        )

    def generate_caption(self, req: CaptionRequest) -> CaptionResult:
        cfg = self.selectors.get("claude_web", {})
        url = cfg.get("url", "https://claude.ai/new")
        prompt = build_caption_prompt(req)

        def _work(page: Any) -> CaptionResult:
            self.guard.inspect_page(page)
            resp_selectors = cfg.get("response_blocks", [])
            prev_count = 0
            for sel in resp_selectors:
                try:
                    prev_count = max(prev_count, page.locator(sel).count())
                except Exception:
                    pass

            valid_imgs = [str(p) for p in req.image_paths[:4] if p.exists() and p.is_file()]
            if valid_imgs:
                for sel in cfg.get("file_input", []):
                    try:
                        fi = page.locator(sel).first
                        if fi.count() > 0:
                            fi.set_input_files(valid_imgs)
                            time.sleep(1.0)
                            break
                    except Exception:
                        continue

            input_loc = _first_visible(page, cfg.get("prompt_input", []), timeout_ms=15_000)
            if not input_loc:
                self.guard.inspect_page(page)
                raise ProviderUnavailableError(
                    "Claude 웹 입력창을 찾지 못했습니다. selectors.json을 확인하세요."
                )
            input_loc.click()
            input_loc.fill(prompt)
            time.sleep(0.4)

            send_loc = _first_visible(page, cfg.get("send_button", []), timeout_ms=5_000)
            if send_loc:
                send_loc.click()
            else:
                page.keyboard.press("Enter")

            text = _wait_stable_text(
                page, resp_selectors, prev_count=prev_count, timeout_s=self.timeout_seconds
            )
            return CaptionResult(text=text, provider_used=CaptionSource.CLAUDE_WEB)

        return self.chrome.run_with_page(url, _work)
