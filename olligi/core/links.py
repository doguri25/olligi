"""외부 토큰 · API 키 · 콘솔 발급 페이지 공식 URL 상수 및 브라우저 열기 유틸."""

from __future__ import annotations

import webbrowser

GEMINI_API_KEY_URL = "https://aistudio.google.com/app/apikey"
CLAUDE_API_KEY_URL = "https://console.anthropic.com/settings/keys"
META_APPS_CONSOLE_URL = "https://developers.facebook.com/apps/"
META_GRAPH_EXPLORER_URL = "https://developers.facebook.com/tools/explorer/"
META_TOKEN_DEBUGGER_URL = "https://developers.facebook.com/tools/debug/accesstoken/"
GAS_HOME_URL = "https://script.google.com/home"
GOOGLE_DRIVE_URL = "https://drive.google.com/drive/my-drive"
GOOGLE_CLOUD_OAUTH_URL = "https://console.cloud.google.com/apis/credentials"
CLOUDFLARE_R2_URL = "https://dash.cloudflare.com/?to=/:account/r2/overview"

ALL_ISSUANCE_URLS: dict[str, str] = {
    "gemini_api_key": GEMINI_API_KEY_URL,
    "claude_api_key": CLAUDE_API_KEY_URL,
    "meta_apps_console": META_APPS_CONSOLE_URL,
    "meta_graph_explorer": META_GRAPH_EXPLORER_URL,
    "meta_token_debugger": META_TOKEN_DEBUGGER_URL,
    "gas_home": GAS_HOME_URL,
    "google_drive": GOOGLE_DRIVE_URL,
    "google_cloud_oauth": GOOGLE_CLOUD_OAUTH_URL,
    "cloudflare_r2": CLOUDFLARE_R2_URL,
}


def open_link(url: str) -> bool:
    """시스템 기본 브라우저로 공식 발급/콘솔 페이지를 연다."""
    if not url or not url.startswith(("https://", "http://")):
        return False
    return bool(webbrowser.open(url))
