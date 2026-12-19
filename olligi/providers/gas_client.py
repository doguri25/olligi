"""Google Apps Script (GAS) Web App HMAC-SHA256 서명 클라이언트."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from olligi.providers.base import OlligiError


def compute_hmac_signature(secret: str, timestamp: str, body: str) -> str:
    msg = f"{timestamp}.{body}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


class GasWebAppClient:
    """배포된 GAS Web App과 안전하게 통신한다."""

    def __init__(self, web_app_url: str, hmac_secret: str, timeout: float = 120.0) -> None:
        self.web_app_url = web_app_url.strip()
        self.hmac_secret = hmac_secret.strip()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.web_app_url and self.hmac_secret)

    def _call(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.is_configured():
            raise OlligiError("GAS Web App URL 또는 HMAC 시크릿이 설정되지 않았습니다.")
        body_dict = {"action": action, "payload": payload or {}}
        body_str = json.dumps(body_dict, ensure_ascii=False, separators=(",", ":"))
        ts = str(int(time.time()))
        sig = compute_hmac_signature(self.hmac_secret, ts, body_str)
        headers = {
            "Content-Type": "application/json",
            "X-Olligi-Timestamp": ts,
            "X-Olligi-Signature": sig,
        }
        try:
            with httpx.Client(follow_redirects=True, timeout=self.timeout) as client:
                resp = client.post(self.web_app_url, content=body_str.encode("utf-8"), headers=headers)
            if resp.status_code >= 400:
                raise OlligiError(f"GAS Web App 호출 실패 (HTTP {resp.status_code}): {resp.text[:300]}")
            return resp.json()
        except OlligiError:
            raise
        except Exception as exc:
            raise OlligiError(f"GAS Web App 통신 오류: {exc}") from exc

    def health(self) -> dict[str, Any]:
        return self._call("health")

    def sync_config(self, config_payload: dict[str, Any]) -> dict[str, Any]:
        return self._call("sync_config", config_payload)

    def publish_ready_folder(self, folder_id: str) -> dict[str, Any]:
        return self._call("publish_ready_folder", {"folder_id": folder_id})

    def status(self) -> dict[str, Any]:
        return self._call("status")
