"""CAPTCHA / 2FA / 로그인 만료 감지 및 안전 일시정지 가드.

절대 우회 시도를 하지 않고 즉시 UserActionRequiredError를 발생시켜
사용자가 직접 Chrome 창에서 인증을 마치도록 안내한다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from olligi.providers.base import UserActionRequiredError


def load_selectors() -> dict[str, Any]:
    """소스 실행 및 PyInstaller 번들 모두에서 selectors.json을 로드한다."""
    candidates = [
        Path(__file__).parent / "selectors.json",
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "olligi" / "browser" / "selectors.json")
    for path in candidates:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


class SafetyGuard:
    """브라우저 페이지에서 인증/봇 검증 화면을 감지해 안전 중단한다."""

    def __init__(self, selectors: dict[str, Any] | None = None) -> None:
        data = selectors if selectors is not None else load_selectors()
        cfg = data.get("safety_guard", {})
        self.login_url_patterns: list[str] = cfg.get("login_url_patterns", [])
        self.captcha_selectors: list[str] = cfg.get("captcha_selectors", [])
        self.challenge_keywords: list[str] = cfg.get("challenge_keywords", [])

    def check_url_and_text(self, url: str, body_text: str = "", has_captcha_elem: bool = False) -> None:
        low_url = (url or "").lower()
        for pat in self.login_url_patterns:
            if pat.lower() in low_url:
                raise UserActionRequiredError(
                    f"로그인이 필요합니다. 열린 Chrome 창에서 로그인을 완료한 뒤 다시 시도해 주세요. ({pat})",
                    url=url,
                    reason="LOGIN_REQUIRED",
                )
        if has_captcha_elem:
            raise UserActionRequiredError(
                "보안 검증(CAPTCHA)이 감지되어 자동화를 안전하게 일시 정지했습니다. "
                "Chrome 창에서 직접 완료한 뒤 계속 진행해 주세요.",
                url=url,
                reason="CAPTCHA_DETECTED",
            )
        low_text = (body_text or "").lower()
        for kw in self.challenge_keywords:
            if kw.lower() in low_text:
                raise UserActionRequiredError(
                    f"추가 보안 확인이 감지되어 자동화를 일시 정지했습니다. ({kw})",
                    url=url,
                    reason="CHALLENGE_DETECTED",
                )

    def inspect_page(self, page: Any) -> None:
        url = getattr(page, "url", "") or ""
        has_captcha = False
        for sel in self.captcha_selectors:
            try:
                if page.locator(sel).count() > 0:
                    has_captcha = True
                    break
            except Exception:
                continue
        body_text = ""
        try:
            body_text = (page.locator("body").inner_text(timeout=2000) or "")[:4000]
        except Exception:
            pass
        self.check_url_and_text(url=url, body_text=body_text, has_captcha_elem=has_captcha)
