"""OS Keyring 자격증명 저장소 및 민감정보 로그 마스킹 필터."""

from __future__ import annotations

import logging
import os
import re

from olligi.version import KEYRING_SERVICE

# Keyring 저장 키 상수
META_LONG_LIVED_TOKEN = "meta_long_lived_token"
META_APP_ID = "meta_app_id"
META_APP_SECRET = "meta_app_secret"
META_IG_USER_ID = "meta_ig_user_id"
GOOGLE_OAUTH_CLIENT_JSON = "google_oauth_client_json"
GOOGLE_OAUTH_TOKEN_JSON = "google_oauth_token_json"
GEMINI_API_KEY = "gemini_api_key"
CLAUDE_API_KEY = "claude_api_key"
GAS_HMAC_SECRET = "gas_hmac_secret"
S3_ACCESS_KEY_ID = "s3_access_key_id"
S3_SECRET_ACCESS_KEY = "s3_secret_access_key"

ACCOUNT_SECRET_FIELDS = ("meta_token", "ig_user_id", "app_id", "app_secret")


def account_secret_key(account_id: str, field: str) -> str:
    return f"acc:{account_id}:{field}"

_REDACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:EA|IG)[A-Za-z0-9_-]{20,}"), "***REDACTED_META_TOKEN***"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{20,}\b"), "***REDACTED_GEMINI_KEY***"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{10,}\b"), "***REDACTED_CLAUDE_KEY***"),
    (re.compile(r"(access_token=)[^&\s\"']+"), r"\1***REDACTED***"),
    (re.compile(r"(client_secret=)[^&\s\"']+"), r"\1***REDACTED***"),
    (re.compile(r"(X-Olligi-Signature[\"']?\s*[:=]\s*[\"']?)[a-fA-F0-9]{32,}"), r"\1***REDACTED***"),
    (re.compile(r"(Authorization[\"']?\s*:\s*[\"']?Bearer\s+)[^\s\"']+"), r"\1***REDACTED***"),
]


def redact_text(text: str) -> str:
    """로그 및 UI 표시용 텍스트에서 토큰/API 키 패턴을 마스킹한다."""
    if not text:
        return text
    result = text
    for pattern, repl in _REDACT_PATTERNS:
        result = pattern.sub(repl, result)
    return result


class RedactingLogFilter(logging.Filter):
    """Python logging 레코드에 민감정보 마스킹을 자동 적용한다."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            formatted = record.getMessage()
        except Exception:
            return True
        masked = redact_text(formatted)
        if masked != formatted:
            record.msg = masked
            record.args = ()
        return True


class SecretStore:
    """OS Keyring 래퍼. 테스트/CI 환경에서는 OLLIGI_INMEMORY_KEYRING=1로 메모리 백엔드 사용."""

    def __init__(self, service_name: str = KEYRING_SERVICE, use_memory: bool | None = None) -> None:
        self.service_name = service_name
        if use_memory is None:
            use_memory = os.environ.get("OLLIGI_INMEMORY_KEYRING") == "1"
        self._use_memory = use_memory
        self._memory: dict[str, str] = {}
        self._cache: dict[str, str | None] = {}

    def get(self, key: str) -> str | None:
        if self._use_memory:
            return self._memory.get(key)
        if key in self._cache:
            return self._cache[key]
        try:
            import keyring

            val = keyring.get_password(self.service_name, key)
            result = val if val else None
            self._cache[key] = result
            return result
        except Exception:
            return self._memory.get(key)

    def set(self, key: str, value: str) -> None:
        if self._use_memory:
            if value:
                self._memory[key] = value
            else:
                self._memory.pop(key, None)
            return
        try:
            import keyring

            if value:
                keyring.set_password(self.service_name, key, value)
                self._cache[key] = value
            else:
                self.delete(key)
        except Exception:
            # Keyring 데몬이 없는 헤드리스 Linux 환경 fallback (세션 내 메모리)
            if value:
                self._memory[key] = value
                self._cache[key] = value
            else:
                self._memory.pop(key, None)
                self._cache[key] = None

    def delete(self, key: str) -> None:
        self._cache[key] = None
        if self._use_memory:
            self._memory.pop(key, None)
            return
        try:
            import keyring

            keyring.delete_password(self.service_name, key)
        except Exception:
            self._memory.pop(key, None)

    def has(self, key: str) -> bool:
        val = self.get(key)
        return bool(val and val.strip())

    def get_account_secret(
        self,
        account_id: str,
        field: str,
        fallback_global_key: str | None = None,
    ) -> str | None:
        val = self.get(account_secret_key(account_id, field))
        if val:
            return val
        if fallback_global_key and account_id == "default":
            return self.get(fallback_global_key)
        return None

    def set_account_secret(self, account_id: str, field: str, value: str) -> None:
        self.set(account_secret_key(account_id, field), value)

    def delete_account_secrets(self, account_id: str) -> None:
        for field in ACCOUNT_SECRET_FIELDS:
            self.delete(account_secret_key(account_id, field))

    def snapshot_status(self) -> dict[str, bool]:
        keys = [
            META_LONG_LIVED_TOKEN,
            META_APP_ID,
            META_APP_SECRET,
            META_IG_USER_ID,
            GOOGLE_OAUTH_CLIENT_JSON,
            GOOGLE_OAUTH_TOKEN_JSON,
            GEMINI_API_KEY,
            CLAUDE_API_KEY,
            GAS_HMAC_SECRET,
            S3_ACCESS_KEY_ID,
            S3_SECRET_ACCESS_KEY,
        ]
        return {k: self.has(k) for k in keys}
