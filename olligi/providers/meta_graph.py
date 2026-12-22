"""Meta Instagram Graph API 클라이언트 (IMAGE / CAROUSEL / REELS + 토큰 교환/검증)."""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable

import httpx

from olligi.core.models import MediaType, PublishResult
from olligi.providers.base import (
    PUBLISH_UNKNOWN,
    PUBLISH_UNKNOWN_MESSAGE,
    OlligiError,
    RateLimitError,
    TokenExpiredError,
    UserActionRequiredError,
)

logger = logging.getLogger(__name__)

RATE_LIMIT_CODES = {4, 17, 32, 613}
TOKEN_EXPIRED_CODES = {190}
TRANSIENT_MEDIA_CODES = {9004, 9007, 2207001}

_IG_FIELDS_RICH = "id,username,name,followers_count,profile_picture_url"
_IG_FIELDS_MIN = "id,username,name"
_IG_FIELDS_BARE = "id,username"
_PAGE_FIELDS_RICH = (
    f"id,name,access_token,instagram_business_account{{{_IG_FIELDS_RICH}}},"
    f"connected_instagram_account{{{_IG_FIELDS_RICH}}}"
)
_PAGE_FIELDS_MIN = (
    "id,name,access_token,instagram_business_account{id,username},"
    "connected_instagram_account{id,username}"
)
_PAGE_FIELDS_BARE = "id,name,access_token,instagram_business_account"
_IG_LOGIN_ME_RICH = "id,user_id,username,name,account_type,followers_count,profile_picture_url"
_IG_LOGIN_ME_MIN = "id,user_id,username,name,account_type"
_IG_LOGIN_ME_BARE = "id,username"

_ACCESS_TOKEN_PARAM_RE = re.compile(r"access_token=([^&\s#]+)", re.IGNORECASE)
_BEARER_PREFIX_RE = re.compile(r"^bearer\s+", re.IGNORECASE)


def sanitize_access_token(token: str) -> str:
    """복사/붙여넣기 과정에서 섞인 공백·줄바꿈·따옴표·Bearer·URL 파라미터를 안전하게 제거한다."""
    s = (token or "").strip()
    if not s:
        return ""
    m = _ACCESS_TOKEN_PARAM_RE.search(s)
    if m and ("?" in s or "#" in s or "&" in s or s.lower().startswith("access_token=")):
        s = m.group(1)
    s = _BEARER_PREFIX_RE.sub("", s).strip()
    s = s.strip("\"'`").rstrip(",;").strip("\"'`")
    s = re.sub(r"[\r\n\t ]+", "", s)
    return s


def is_instagram_login_token(token: str) -> bool:
    """Instagram Login API 토큰(IGAA/IGA/IGQ...) 여부를 판별한다."""
    return sanitize_access_token(token).startswith("IG")


class MetaGraphClient:
    """Meta Instagram Graph API v21.0+ 래퍼 (Facebook Graph & Instagram Login 공용)."""

    def __init__(
        self,
        access_token: str,
        ig_user_id: str,
        api_version: str = "v21.0",
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        self.access_token = sanitize_access_token(access_token)
        self.ig_user_id = ig_user_id.strip()
        self.api_version = api_version.strip("/")
        self.is_ig_login = is_instagram_login_token(self.access_token)
        self.fb_base_url = f"https://graph.facebook.com/{self.api_version}"
        self.ig_base_url = f"https://graph.instagram.com/{self.api_version}"
        self.base_url = self.ig_base_url if self.is_ig_login else self.fb_base_url
        self._client = http_client
        self._sleep = sleep_fn
        self.max_retries = max_retries

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        base_url_override: str | None = None,
    ) -> dict[str, Any]:
        root = (base_url_override or self.base_url).rstrip("/")
        url = f"{root}/{path.lstrip('/')}"
        req_params = dict(params or {})
        req_data = dict(data or {})
        if method.upper() == "GET":
            req_params.setdefault("access_token", self.access_token)
        else:
            req_data.setdefault("access_token", self.access_token)

        last_err: Exception | None = None
        lost: Exception | None = None  # 응답을 못 받은 시도. 뒤 시도가 거부돼도 앞 요청은 처리됐을 수 있다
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
                    raise last_err from lost

                err = payload.get("error") if isinstance(payload, dict) else None
                if err:
                    code = int(err.get("code", 0) or 0)
                    msg = str(err.get("message", "Meta Graph API error"))
                    if code in TOKEN_EXPIRED_CODES:
                        raise TokenExpiredError(f"Meta 토큰 만료/무효 (코드 {code}): {msg}") from lost
                    if code in RATE_LIMIT_CODES:
                        wait = [60.0, 180.0, 600.0][min(attempt, 2)]
                        last_err = RateLimitError(f"Meta Rate Limit (코드 {code}): {msg}")
                        if attempt < self.max_retries - 1:
                            self._sleep(wait)
                            continue
                        raise last_err from lost
                    if code in TRANSIENT_MEDIA_CODES and attempt < self.max_retries - 1:
                        self._sleep(15.0 * (attempt + 1))
                        continue
                    raise OlligiError(f"Meta Graph API 오류 (코드 {code}): {msg}")

                if resp.status_code >= 500:
                    last_err = lost = OlligiError(f"Meta 서버 일시 오류 (HTTP {resp.status_code})")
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
                last_err = lost = OlligiError(f"Meta API 네트워크 오류: {exc}")
                if attempt < self.max_retries - 1:
                    self._sleep([5.0, 15.0, 45.0][min(attempt, 2)])
                    continue
                raise last_err from exc
        if last_err:
            raise last_err
        raise OlligiError("Meta Graph API 알 수 없는 오류")

    def verify_account(self) -> dict[str, Any]:
        return self._request("GET", self.ig_user_id, params={"fields": "id,username,name,media_count"})

    def _try_get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        base_url_override: str | None = None,
        ignore_token_error: bool = False,
    ) -> dict[str, Any] | None:
        try:
            return self._request("GET", path, params=params, base_url_override=base_url_override)
        except TokenExpiredError as exc:
            if ignore_token_error:
                logger.debug("Meta discovery token error ignored (%s): %s", path, exc)
                return None
            raise
        except OlligiError as exc:
            logger.debug("Meta discovery fallback skipped (%s): %s", path, exc)
            return None

    def discover_all_ig_accounts(
        self,
        app_id: str = "",
        app_secret: str = "",
        explicit_ig_user_id: str = "",
    ) -> list[dict[str, Any]]:
        """모든 유형의 Meta/Instagram 토큰에서 연결된 Instagram Professional 계정을 다중 전략으로 탐색한다.

        다른 호스트(예: Facebook 토큰을 graph.instagram.com으로 시험)에서 반환되는
        코드 190('Cannot parse access token')은 정상 토큰을 가리지 않도록 무시한다.
        """
        accounts: list[dict[str, Any]] = []
        seen_ig: set[str] = set()
        primary_host_accepted = False
        primary_token_err: TokenExpiredError | None = None

        def _probe(
            path: str,
            params: dict[str, Any] | None = None,
            base_url_override: str | None = None,
            is_primary: bool = False,
        ) -> dict[str, Any] | None:
            nonlocal primary_host_accepted, primary_token_err
            try:
                res = self._request("GET", path, params=params, base_url_override=base_url_override)
                if isinstance(res, dict):
                    if is_primary:
                        primary_host_accepted = True
                    return res
                return None
            except TokenExpiredError as exc:
                if is_primary and primary_token_err is None:
                    primary_token_err = exc
                logger.debug("Meta probe token error (%s, primary=%s): %s", path, is_primary, exc)
                return None
            except OlligiError as exc:
                logger.debug("Meta probe error (%s): %s", path, exc)
                return None

        def _add_ig(
            ig: dict[str, Any] | None, page_id: str = "", page_name: str = "", page_token: str = ""
        ) -> None:
            if not isinstance(ig, dict):
                return
            ig_id = str(ig.get("user_id") or ig.get("id") or "").strip()
            if not ig_id or ig_id in seen_ig:
                return
            seen_ig.add(ig_id)
            accounts.append(
                {
                    "page_id": page_id,
                    "page_name": page_name,
                    "ig_user_id": ig_id,
                    "username": str(ig.get("username", "")),
                    "name": str(ig.get("name", "")),
                    "followers_count": int(ig.get("followers_count", 0) or 0),
                    "profile_picture_url": str(ig.get("profile_picture_url", "")),
                    "page_token": page_token,
                }
            )

        def _extract_inline_page(page: dict[str, Any]) -> bool:
            before = len(accounts)
            pid = str(page.get("id", ""))
            pname = str(page.get("name", ""))
            ptok = str(page.get("access_token") or "")
            _add_ig(page.get("instagram_business_account"), page_id=pid, page_name=pname, page_token=ptok)
            _add_ig(page.get("connected_instagram_account"), page_id=pid, page_name=pname, page_token=ptok)
            return len(accounts) > before

        def _inspect_page(page: dict[str, Any] | None) -> None:
            if not isinstance(page, dict):
                return
            if _extract_inline_page(page):
                return
            pid = str(page.get("id") or "").strip()
            if not pid:
                return
            page_tok = sanitize_access_token(str(page.get("access_token") or "")) or self.access_token
            pname = str(page.get("name", ""))
            # 페이지 전용 토큰으로 재조회
            detail = _probe(
                pid,
                params={"fields": _PAGE_FIELDS_MIN, "access_token": page_tok},
                base_url_override=self.fb_base_url,
                is_primary=False,
            )
            if isinstance(detail, dict) and _extract_inline_page(detail):
                return
            ig_list = _probe(
                f"{pid}/instagram_accounts",
                params={"fields": _IG_FIELDS_BARE, "access_token": page_tok},
                base_url_override=self.fb_base_url,
                is_primary=False,
            )
            if isinstance(ig_list, dict):
                for item in ig_list.get("data", []) or []:
                    _add_ig(item, page_id=pid, page_name=pname, page_token=str(page.get("access_token") or ""))

        def _fetch_ig_node(
            node_id: str,
            base_url: str,
            is_primary: bool = False,
            token_override: str | None = None,
        ) -> dict[str, Any] | None:
            for fields in (_IG_FIELDS_RICH, _IG_FIELDS_MIN, _IG_FIELDS_BARE):
                params: dict[str, Any] = {"fields": fields}
                if token_override:
                    params["access_token"] = token_override
                res = _probe(node_id, params=params, base_url_override=base_url, is_primary=is_primary)
                if isinstance(res, dict) and (res.get("id") or res.get("user_id")):
                    return res
            return None

        # 0) 사용자가 직접 지정한 Instagram User ID 최우선 조회
        eid = (explicit_ig_user_id or "").strip()
        if eid and eid not in seen_ig:
            direct = _fetch_ig_node(eid, base_url=self.base_url, is_primary=True)
            if direct is None:
                alt_base = self.ig_base_url if not self.is_ig_login else self.fb_base_url
                direct = _fetch_ig_node(eid, base_url=alt_base, is_primary=False)
            if isinstance(direct, dict):
                _add_ig(direct, page_name="직접 IG ID 연결")

        # 1) Instagram Login API 토큰 (IGAA/IGA/IGQ...)
        if self.is_ig_login and not accounts:
            for fields in (_IG_LOGIN_ME_RICH, _IG_LOGIN_ME_MIN, _IG_LOGIN_ME_BARE):
                res = _probe("me", params={"fields": fields}, base_url_override=self.ig_base_url, is_primary=True)
                if isinstance(res, dict) and (res.get("user_id") or res.get("id")):
                    _add_ig(res, page_name="Instagram Login")
                    break

        # 2) Facebook User Pages (me/accounts, 필드 단계 폴백 + 페이지네이션)
        if not accounts and not self.is_ig_login:
            chosen_fields: str | None = None
            first_pages: dict[str, Any] | None = None
            for cand in (_PAGE_FIELDS_RICH, _PAGE_FIELDS_MIN, _PAGE_FIELDS_BARE, "id,name,access_token"):
                res = _probe(
                    "me/accounts",
                    params={"limit": 100, "fields": cand},
                    base_url_override=self.fb_base_url,
                    is_primary=True,
                )
                if isinstance(res, dict):
                    chosen_fields = cand
                    first_pages = res
                    break

            pages_res = first_pages
            for _ in range(5):
                if not isinstance(pages_res, dict):
                    break
                for page in pages_res.get("data", []) or []:
                    _inspect_page(page)
                after = ((pages_res.get("paging") or {}).get("cursors") or {}).get("after")
                has_next = bool((pages_res.get("paging") or {}).get("next"))
                if not after or not has_next or not chosen_fields:
                    break
                pages_res = _probe(
                    "me/accounts",
                    params={"limit": 100, "fields": chosen_fields, "after": after},
                    base_url_override=self.fb_base_url,
                    is_primary=True,
                )

        # 3) Facebook Page Access Token (/me 자체가 페이지인 경우)
        if not accounts and not self.is_ig_login:
            for cand in (_PAGE_FIELDS_RICH, _PAGE_FIELDS_MIN, _PAGE_FIELDS_BARE):
                me_page = _probe("me", params={"fields": cand}, base_url_override=self.fb_base_url, is_primary=True)
                if isinstance(me_page, dict):
                    _extract_inline_page(me_page)
                    break
            if not accounts:
                me_ig = _probe(
                    "me/instagram_accounts",
                    params={"fields": _IG_FIELDS_BARE},
                    base_url_override=self.fb_base_url,
                    is_primary=False,
                )
                if isinstance(me_ig, dict):
                    for item in me_ig.get("data", []) or []:
                        _add_ig(item, page_name="Facebook Page")

        # 4) Business Manager / System User (me/assigned_pages, me/businesses)
        if not accounts and not self.is_ig_login:
            assigned = _probe(
                "me/assigned_pages",
                params={"limit": 100, "fields": _PAGE_FIELDS_MIN},
                base_url_override=self.fb_base_url,
                is_primary=False,
            )
            if isinstance(assigned, dict):
                for page in assigned.get("data", []) or []:
                    _inspect_page(page)

            biz_fields = (
                "id,name,"
                "owned_pages{id,name,access_token,instagram_business_account{id,username}},"
                "client_pages{id,name,access_token,instagram_business_account{id,username}},"
                "owned_instagram_accounts{id,username},"
                "client_instagram_accounts{id,username}"
            )
            biz_res = _probe(
                "me/businesses",
                params={"limit": 50, "fields": biz_fields},
                base_url_override=self.fb_base_url,
                is_primary=False,
            )
            if biz_res is None:
                biz_res = _probe(
                    "me/businesses",
                    params={"limit": 50, "fields": "id,name"},
                    base_url_override=self.fb_base_url,
                    is_primary=False,
                )
            if isinstance(biz_res, dict):
                for biz in biz_res.get("data", []) or []:
                    if not isinstance(biz, dict):
                        continue
                    bid = str(biz.get("id") or "").strip()
                    bname = str(biz.get("name", "Business Portfolio"))
                    for page in ((biz.get("owned_pages") or {}).get("data") or []):
                        _inspect_page(page)
                    for page in ((biz.get("client_pages") or {}).get("data") or []):
                        _inspect_page(page)
                    for ig in ((biz.get("owned_instagram_accounts") or {}).get("data") or []):
                        _add_ig(ig, page_name=bname)
                    for ig in ((biz.get("client_instagram_accounts") or {}).get("data") or []):
                        _add_ig(ig, page_name=bname)
                    if not accounts and bid:
                        sub_ig = _probe(
                            f"{bid}/owned_instagram_accounts",
                            params={"fields": _IG_FIELDS_BARE},
                            base_url_override=self.fb_base_url,
                            is_primary=False,
                        )
                        if isinstance(sub_ig, dict):
                            for ig in sub_ig.get("data", []) or []:
                                _add_ig(ig, page_name=bname)
                        sub_pages = _probe(
                            f"{bid}/owned_pages",
                            params={"fields": _PAGE_FIELDS_MIN},
                            base_url_override=self.fb_base_url,
                            is_primary=False,
                        )
                        if isinstance(sub_pages, dict):
                            for page in sub_pages.get("data", []) or []:
                                _inspect_page(page)

        # 5) Granular Scopes / profile_id (debug_token, 절대 190 예외로 중단하지 않음)
        if not accounts and not self.is_ig_login:
            inspect_tok = (
                f"{app_id.strip()}|{app_secret.strip()}"
                if (app_id.strip() and app_secret.strip())
                else self.access_token
            )
            dbg_res = _probe(
                "debug_token",
                params={"input_token": self.access_token, "access_token": inspect_tok},
                base_url_override=self.fb_base_url,
                is_primary=False,
            )
            dbg = (dbg_res or {}).get("data") if isinstance(dbg_res, dict) else None
            if isinstance(dbg, dict):
                profile_id = dbg.get("profile_id")
                if profile_id:
                    prof = _probe(
                        str(profile_id),
                        params={"fields": _PAGE_FIELDS_MIN},
                        base_url_override=self.fb_base_url,
                        is_primary=False,
                    )
                    if isinstance(prof, dict):
                        _inspect_page(prof)

                ig_scopes = {
                    "instagram_basic",
                    "instagram_content_publish",
                    "instagram_manage_insights",
                    "instagram_manage_comments",
                }
                page_scopes = {
                    "pages_show_list",
                    "pages_read_engagement",
                    "pages_manage_posts",
                    "business_management",
                }
                for entry in dbg.get("granular_scopes", []) or []:
                    if not isinstance(entry, dict):
                        continue
                    scope = str(entry.get("scope") or "")
                    target_ids = entry.get("target_ids") or []
                    if scope in ig_scopes:
                        for tid in target_ids[:20]:
                            r = _fetch_ig_node(str(tid), base_url=self.fb_base_url, is_primary=False)
                            if isinstance(r, dict):
                                _add_ig(r, page_name="Meta Granular Access")
                    elif scope in page_scopes:
                        for tid in target_ids[:20]:
                            r = _probe(
                                str(tid),
                                params={"fields": _PAGE_FIELDS_MIN},
                                base_url_override=self.fb_base_url,
                                is_primary=False,
                            )
                            if isinstance(r, dict):
                                _inspect_page(r)

        # 6) 교차 호스트 Instagram Login API 폴백 (접두사가 IG가 아니더라도 시도, 190 무시)
        if not accounts and not self.is_ig_login:
            for fields in (_IG_LOGIN_ME_MIN, _IG_LOGIN_ME_BARE):
                ig_me = _probe(
                    "me",
                    params={"fields": fields},
                    base_url_override=self.ig_base_url,
                    is_primary=False,
                )
                if isinstance(ig_me, dict) and ig_me.get("username") and (ig_me.get("user_id") or ig_me.get("id")):
                    _add_ig(ig_me, page_name="Instagram Login")
                    break

        if accounts:
            return accounts
        if primary_token_err is not None and not primary_host_accepted:
            raise primary_token_err
        return []

    def diagnose_token_context(self) -> str:
        """토큰 값 노출 없이 소유자·승인 권한 정보를 요약해 오류 진단에 활용한다."""
        parts: list[str] = []
        me = self._try_get("me", params={"fields": "id,name,username"}, ignore_token_error=True)
        if isinstance(me, dict):
            owner = me.get("username") or me.get("name") or ""
            oid = me.get("id") or ""
            if owner or oid:
                parts.append(f"토큰 소유자={owner or oid}(id:{oid})")
        if not self.is_ig_login:
            perms = self._try_get("me/permissions", ignore_token_error=True)
            if isinstance(perms, dict):
                granted = sorted(
                    str(p.get("permission"))
                    for p in (perms.get("data") or [])
                    if isinstance(p, dict) and p.get("status") == "granted" and p.get("permission")
                )
                if granted:
                    parts.append(f"승인 권한={', '.join(granted[:12])}")
        return " | ".join(parts)

    def exchange_ig_long_lived_token(self, app_secret: str, short_lived_token: str) -> dict[str, Any]:
        """Instagram Login API 단기 토큰을 60일 장기 토큰으로 교환한다."""
        return self._request(
            "GET",
            "access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": app_secret,
                "access_token": short_lived_token,
            },
            base_url_override="https://graph.instagram.com",
        )

    def refresh_ig_long_lived_token(self) -> dict[str, Any]:
        """Instagram Login 장기 토큰을 60일 연장한다 (발급 24시간 뒤부터 가능, App Secret 불필요)."""
        return self._request(
            "GET",
            "refresh_access_token",
            params={"grant_type": "ig_refresh_token"},
            base_url_override="https://graph.instagram.com",
        )

    def can_publish(self) -> bool:
        """게시 권한이 필요한 읽기 전용 엔드포인트로 이 토큰의 게시 가능 여부를 확인한다."""
        return self._try_get(f"{self.ig_user_id}/content_publishing_limit", ignore_token_error=True) is not None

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
        try:
            pub = self._request("POST", f"{self.ig_user_id}/media_publish", data={"creation_id": creation_id})
            ig_media_id = str(pub.get("id", ""))
            if not ig_media_id:
                raise OlligiError(f"media_publish 응답에 id가 없습니다: {pub}")
        except OlligiError as exc:
            # 응답만 놓치고 실제로는 게시됐을 수 있다. 실패로 두면 다음 실행 때 중복 게시된다.
            state = self._try_get(creation_id, params={"fields": "status_code"}, ignore_token_error=True) or {}
            code = str(state.get("status_code", "")).upper()
            if code == "PUBLISHED":
                return PublishResult(ig_media_id=creation_id, media_type=media_type, creation_id=creation_id)
            rejected = isinstance(exc, (TokenExpiredError, RateLimitError)) and exc.__cause__ is None
            if not code and not rejected:
                raise UserActionRequiredError(PUBLISH_UNKNOWN_MESSAGE, reason=PUBLISH_UNKNOWN) from exc
            raise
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
