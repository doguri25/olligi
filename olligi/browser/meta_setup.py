"""Meta for Developers 초기 설정 & 60일 Long-Lived Token 갱신 브라우저 보조."""

from __future__ import annotations

from olligi.browser.chrome_manager import ChromeManager
from olligi.browser.safety_guard import load_selectors


class MetaSetupAssistant:
    """로그인된 Chrome으로 Meta 개발자 콘솔/Graph API Explorer를 열어 초기 설정과 갱신을 돕는다."""

    REQUIRED_SCOPES = (
        "instagram_basic",
        "instagram_content_publish",
        "pages_show_list",
        "pages_read_engagement",
    )

    def __init__(self, chrome: ChromeManager) -> None:
        self.chrome = chrome
        self.selectors = load_selectors().get("meta_developers", {})

    def open_apps_console(self) -> None:
        url = self.selectors.get("apps_url", "https://developers.facebook.com/apps/")
        self.chrome.open_url(url)

    def open_graph_explorer(self) -> None:
        url = self.selectors.get("explorer_url", "https://developers.facebook.com/tools/explorer/")
        self.chrome.open_url(url)
