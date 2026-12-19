"""Meta for Developers 초기 설정, 토큰 갱신 및 Graph API Explorer 토큰 자동 감지 보조."""

from __future__ import annotations

import re
import time
from typing import Any

from olligi.browser.chrome_manager import ChromeManager
from olligi.browser.safety_guard import SafetyGuard, load_selectors
from olligi.providers.base import ProviderUnavailableError

_TOKEN_RE = re.compile(r"\b(EA[A-Za-z0-9]{25,})\b")


class MetaSetupAssistant:
    """내장/외장 브라우저로 Meta 개발자 콘솔/Graph API Explorer를 열어 설정과 토큰 감지를 돕는다."""

    REQUIRED_SCOPES = (
        "instagram_basic",
        "instagram_content_publish",
        "pages_show_list",
        "pages_read_engagement",
    )

    def __init__(self, chrome: ChromeManager) -> None:
        self.chrome = chrome
        self.selectors = load_selectors().get("meta_developers", {})
        self.guard = SafetyGuard()

    def open_apps_console(self) -> None:
        url = self.selectors.get("apps_url", "https://developers.facebook.com/apps/")
        self.chrome.open_url(url)

    def open_graph_explorer(self) -> None:
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")
        self.chrome.open_url(url)

    def capture_token_from_graph_explorer(self, timeout_seconds: int = 180) -> dict[str, str]:
        """Graph API Explorer를 열고 사용자가 토큰을 생성하면 화면 입력창에서 EA... 토큰을 자동 추출한다."""
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")

        def _watch(page: Any) -> dict[str, str]:
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                try:
                    # 입력란(input/textarea) 값만 스캔해 생성된 액세스 토큰 감지
                    values: list[str] = page.evaluate(
                        """() => {
                            const out = [];
                            document.querySelectorAll('input, textarea').forEach(el => {
                                if (el.value && el.value.length > 25) out.push(el.value);
                            });
                            return out;
                        }"""
                    )
                    for val in values:
                        m = _TOKEN_RE.search(val)
                        if m:
                            return {"access_token": m.group(1)}
                except Exception:
                    pass
                time.sleep(1.5)
            raise ProviderUnavailableError(
                "Graph API Explorer에서 토큰을 감지하지 못했습니다. 생성 후 스마트 붙여넣기 탭에 복사해 주세요."
            )

        return self.chrome.run_with_page(url, _watch, timeout_ms=45_000)
