"""Meta Instagram Graph API 클라이언트 (IMAGE / CAROUSEL / REELS + 토큰 교환/검증)."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx

from olligi.core.models import MediaType, PublishResult
from olligi.providers.base import OlligiError, RateLimitError, TokenExpiredError

logger = logging.getLogger(__name__)

RATE_LIMIT_CODES = {4, 17, 32, 613}
TOKEN_EXPIRED_CODES = {190}
TRANSIENT_MEDIA_CODES = {9004, 9007, 2207001}


class MetaGraphClient:
    """Meta Instagram Graph API v21.0+ 래퍼."""

    def __init__(
        self,
        access_token: str,
        ig_user_id: str,
        api_version: str = "v21.0",
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        self.access_token = access_token.strip()
        self.ig_user_id = ig_user_id.strip()
        self.api_version = api_version.strip("/")
        self.base_url = f"https://graph.facebook.com/{self.api_version}"
        self._client = http_client
        self._sleep = sleep_fn
        self.max_retries = max_retries

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None, data: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        req_params = dict(params or {})
        req_data = dict(data or {})
        if method.upper() == "GET":
            req_params.setdefault("access_token", self.access_token)
        else:
            req_data.setdefault("access_token", self.access_token)

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                if self._client is not None:
                    resp = self._client.request(method, url, params=req_params, data=req_data, timeout=60.0)
                else:
                    with httpx.Client(timeout=60.0) as client:
                        resp = client.request(method, url, params=req_params, data=req_data)

                payload: dict[str, Any] = {}
                try:
                    payload = resp.json()
                except Exception:
                    pass

                if resp.status_code == 429:
                    wait = [60.0, 180.0, 600.0][min(attempt, 2)]
                    last_err = RateLimitError(f"Meta API 429 Rate Limit (attempt {attempt + 1})")
                    if attempt < self.max_retries - 1:
                        self._sleep(wait)
                        continue
                    raise last_err

                err = payload.get("error") if isinstance(payload, dict) else None
                if err:
                    code = int(err.get("code", 0) or 0)
                    msg = str(err.get("message", "Meta Graph API error"))
                    if code in TOKEN_EXPIRED_CODES:
                        raise TokenExpiredError(f"Meta 토큰 만료/무효 (코드 {code}): {msg}")
                    if code in RATE_LIMIT_CODES:
                        wait = [60.0, 180.0, 600.0][min(attempt, 2)]
                        last_err = RateLimitError(f"Meta Rate Limit (코드 {code}): {msg}")
                        if attempt < self.max_retries - 1:
                            self._sleep(wait)
                            continue
                        raise last_err
                    if code in TRANSIENT_MEDIA_CODES and attempt < self.max_retries - 1:
                        self._sleep(15.0 * (attempt + 1))
                        continue
                    raise OlligiError(f"Meta Graph API 오류 (코드 {code}): {msg}")

                if resp.status_code >= 500:
                    last_err = OlligiError(f"Meta 서버 일시 오류 (HTTP {resp.status_code})")
                    if attempt < self.max_retries - 1:
                        self._sleep([10.0, 30.0, 90.0][min(attempt, 2)])
                        continue
                    raise last_err

                if resp.status_code >= 400:
                    raise OlligiError(f"Meta API 요청 오류 (HTTP {resp.status_code}): {resp.text[:300]}")

                return payload
            except (TokenExpiredError,):
                raise
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_err = OlligiError(f"Meta API 네트워크 오류: {exc}")
                if attempt < self.max_retries - 1:
                    self._sleep([5.0, 15.0, 45.0][min(attempt, 2)])
                    continue
                raise last_err from exc
        if last_err:
            raise last_err
        raise OlligiError("Meta Graph API 알 수 없는 오류")

    def verify_account(self) -> dict[str, Any]:
        return self._request("GET", self.ig_user_id, params={"fields": "id,username,name,media_count"})

    def discover_all_ig_accounts(self) -> list[dict[str, Any]]:
        """해당 메타 계정의 모든 Facebook Page에 연결된 Instagram Professional 계정 목록을 반환한다."""
        pages = self._request(
            "GET",
            "me/accounts",
            params={
                "fields": "id,name,instagram_business_account{id,username,name,followers_count,profile_picture_url}"
            },
        )
        accounts: list[dict[str, Any]] = []
        seen_ig: set[str] = set()
        for page in pages.get("data", []):
            ig = page.get("instagram_business_account")
            if not ig or not ig.get("id"):
                continue
            ig_id = str(ig["id"])
            if ig_id in seen_ig:
                continue
            seen_ig.add(ig_id)
            accounts.append(
                {
                    "page_id": str(page.get("id", "")),
                    "page_name": str(page.get("name", "")),
                    "ig_user_id": ig_id,
                    "username": str(ig.get("username", "")),
                    "name": str(ig.get("name", "")),
                    "followers_count": int(ig.get("followers_count", 0) or 0),
                    "profile_picture_url": str(ig.get("profile_picture_url", "")),
                }
            )
        return accounts

    def discover_ig_account(self, preferred_username: str = "eueuruaa") -> dict[str, str]:
        """연결된 Facebook Page들 중 Instagram Business Account를 자동 탐색한다."""
        items = self.discover_all_ig_accounts()
        fallback: dict[str, str] | None = None
        for info in items:
            row = {
                "page_id": info["page_id"],
                "page_name": info["page_name"],
                "ig_user_id": info["ig_user_id"],
                "username": info["username"],
            }
            if row["username"].lower() == preferred_username.lower():
                return row
            if fallback is None:
                fallback = row
        if fallback:
            return fallback
        raise OlligiError(
            "연결된 Instagram Professional(비즈니스/크리에이터) 계정을 찾을 수 없습니다. "
            "Facebook Page와 Instagram 계정 연결 상태를 확인하세요."
        )

    def exchange_code_for_token(
        self,
        app_id: str,
        app_secret: str,
        redirect_uri: str,
        code: str,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            "oauth/access_token",
            params={
                "client_id": app_id,
                "client_secret": app_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
        )

    def exchange_long_lived_token(self, app_id: str, app_secret: str, short_lived_token: str) -> dict[str, Any]:
        return self._request(
            "GET",
            "oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "fb_exchange_token": short_lived_token,
            },
        )

    def wait_for_container(self, container_id: str, max_wait_seconds: int = 90, poll_interval: float = 3.0) -> None:
        deadline = time.monotonic() + max_wait_seconds
        while True:
            res = self._request("GET", container_id, params={"fields": "status_code,status"})
            code = str(res.get("status_code", "FINISHED")).upper()
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise OlligiError(f"미디어 컨테이너 처리 실패 ({code}): {res.get('status', '')}")
            if time.monotonic() >= deadline:
                raise OlligiError(f"미디어 컨테이너 처리 대기 시간 초과 ({container_id}, 마지막 상태: {code})")
            self._sleep(poll_interval)

    def _publish_container(self, creation_id: str, media_type: MediaType) -> PublishResult:
        pub = self._request("POST", f"{self.ig_user_id}/media_publish", data={"creation_id": creation_id})
        ig_media_id = str(pub.get("id", ""))
        if not ig_media_id:
            raise OlligiError(f"media_publish 응답에 id가 없습니다: {pub}")
        permalink: str | None = None
        try:
            info = self._request("GET", ig_media_id, params={"fields": "permalink"})
            permalink = info.get("permalink")
        except Exception:
            pass
        return PublishResult(
            ig_media_id=ig_media_id,
            media_type=media_type,
            permalink=permalink,
            creation_id=creation_id,
        )

    def publish_single_image(self, image_url: str, caption: str) -> PublishResult:
        created = self._request(
            "POST",
            f"{self.ig_user_id}/media",
            data={"image_url": image_url, "caption": caption},
        )
        creation_id = str(created["id"])
        self.wait_for_container(creation_id, max_wait_seconds=60)
        return self._publish_container(creation_id, MediaType.IMAGE)

    def publish_carousel(self, image_urls: list[str], caption: str) -> PublishResult:
        if not (2 <= len(image_urls) <= 10):
            raise OlligiError(f"캐러셀 이미지는 2~10장이어야 합니다. (현재 {len(image_urls)}장)")
        child_ids: list[str] = []
        for url in image_urls:
            child = self._request(
                "POST",
                f"{self.ig_user_id}/media",
                data={"image_url": url, "is_carousel_item": "true"},
            )
            cid = str(child["id"])
            self.wait_for_container(cid, max_wait_seconds=60)
            child_ids.append(cid)

        parent = self._request(
            "POST",
            f"{self.ig_user_id}/media",
            data={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
            },
        )
        parent_id = str(parent["id"])
        self.wait_for_container(parent_id, max_wait_seconds=90)
        return self._publish_container(parent_id, MediaType.CAROUSEL)

    def publish_reels(
        self,
        video_url: str,
        caption: str,
        cover_url: str | None = None,
        share_to_feed: bool = True,
    ) -> PublishResult:
        data: dict[str, Any] = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        }
        if cover_url:
            data["cover_url"] = cover_url
        created = self._request("POST", f"{self.ig_user_id}/media", data=data)
        creation_id = str(created["id"])
        self.wait_for_container(creation_id, max_wait_seconds=300, poll_interval=5.0)
        return self._publish_container(creation_id, MediaType.REELS)
