"""로그인된 Chrome CDP를 통한 Gemini 웹(gemini.google.com) 캡션/이미지 생성 어댑터."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx

from olligi.browser.chrome_manager import ChromeManager
from olligi.browser.safety_guard import SafetyGuard, load_selectors
from olligi.core.models import CaptionRequest, CaptionResult, CaptionSource
from olligi.providers.base import ProviderUnavailableError
from olligi.providers.gemini_api import build_caption_prompt


def _first_visible(page: Any, selectors: list[str], timeout_ms: int = 10_000):
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while time.monotonic() < deadline:
        for sel in selectors:
            loc = page.locator(sel).first
            try:
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
        time.sleep(0.3)
    return None


def _wait_stable_text(page: Any, selectors: list[str], prev_count: int, timeout_s: int = 90) -> str:
    deadline = time.monotonic() + timeout_s
    last_text = ""
    stable_ticks = 0
    while time.monotonic() < deadline:
        best = ""
        for sel in selectors:
            try:
                loc = page.locator(sel)
                cnt = loc.count()
                if cnt > prev_count:
                    txt = (loc.nth(cnt - 1).inner_text(timeout=2000) or "").strip()
                    if len(txt) > len(best):
                        best = txt
            except Exception:
                continue
        if best:
            if best == last_text:
                stable_ticks += 1
                if stable_ticks >= 3:
                    return best
            else:
                last_text = best
                stable_ticks = 0
        time.sleep(1.5)
    if last_text:
        return last_text
    raise ProviderUnavailableError("웹 AI 응답을 기다리는 중 시간이 초과되었습니다.")


class GeminiWebProvider:
    name = "gemini_web"

    def __init__(self, chrome: ChromeManager, timeout_seconds: int = 120) -> None:
        self.chrome = chrome
        self.timeout_seconds = timeout_seconds
        self.selectors = load_selectors()
        self.guard = SafetyGuard(self.selectors)

    def is_available(self) -> bool:
        from olligi.browser.chrome_manager import detect_chrome_executable

        return self.chrome.is_cdp_alive() or bool(
            detect_chrome_executable(self.chrome.config.executable_path)
        )

    def _submit_prompt(self, page: Any, prompt: str, image_paths: list[Path]) -> int:
        cfg = self.selectors.get("gemini_web", {})
        self.guard.inspect_page(page)

        resp_selectors = cfg.get("response_blocks", [])
        prev_count = 0
        for sel in resp_selectors:
            try:
                prev_count = max(prev_count, page.locator(sel).count())
            except Exception:
                pass

        valid_imgs = [str(p) for p in image_paths[:4] if p.exists() and p.is_file()]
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
            raise ProviderUnavailableError("Gemini 웹 입력창을 찾지 못했습니다. selectors.json을 확인하세요.")
        input_loc.click()
        input_loc.fill(prompt)
        time.sleep(0.5)

        send_loc = _first_visible(page, cfg.get("send_button", []), timeout_ms=5_000)
        if send_loc:
            send_loc.click()
        else:
            page.keyboard.press("Enter")
        return prev_count

    def generate_caption(self, req: CaptionRequest) -> CaptionResult:
        cfg = self.selectors.get("gemini_web", {})
        url = cfg.get("url", "https://gemini.google.com/app")
        prompt = build_caption_prompt(req)

        def _work(page: Any) -> CaptionResult:
            prev = self._submit_prompt(page, prompt, req.image_paths)
            text = _wait_stable_text(
                page, cfg.get("response_blocks", []), prev_count=prev, timeout_s=self.timeout_seconds
            )
            return CaptionResult(text=text, provider_used=CaptionSource.GEMINI_WEB)

        return self.chrome.run_with_page(url, _work)

    def generate_template(self, prompt: str, width: int, height: int, out_path: Path) -> Path:
        cfg = self.selectors.get("gemini_web", {})
        url = cfg.get("url", "https://gemini.google.com/app")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        full_prompt = (
            f"인스타그램 게시물 배경 템플릿 이미지를 {width}x{height} 비율로 생성해줘. "
            f"텍스트는 넣지 말고 깔끔한 미니멀 스타일로 제작해줘. 설명: {prompt}"
        )

        def _work(page: Any) -> Path:
            img_selectors = cfg.get("generated_images", [])
            prev_imgs = 0
            for sel in img_selectors:
                try:
                    prev_imgs = max(prev_imgs, page.locator(sel).count())
                except Exception:
                    pass
            self._submit_prompt(page, full_prompt, [])
            deadline = time.monotonic() + self.timeout_seconds
            while time.monotonic() < deadline:
                for sel in img_selectors:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > prev_imgs:
                            el = loc.nth(loc.count() - 1)
                            src = el.get_attribute("src") or ""
                            if src.startswith("http"):
                                resp = httpx.get(src, timeout=30.0)
                                if resp.status_code == 200 and len(resp.content) > 10_000:
                                    out_path.write_bytes(resp.content)
                                    return out_path
                            elif src.startswith("data:image/"):
                                import base64

                                _, b64 = src.split(",", 1)
                                out_path.write_bytes(base64.b64decode(b64))
                                return out_path
                    except Exception:
                        continue
                time.sleep(2.0)
            raise ProviderUnavailableError("Gemini 웹에서 생성된 이미지를 추출하지 못했습니다.")

        return self.chrome.run_with_page(url, _work)
