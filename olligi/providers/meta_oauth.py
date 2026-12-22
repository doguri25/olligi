"""간편 Meta/Instagram 계정 연동: 스마트 붙여넣기 파서, 자동 계정 조회, 로컬 OAuth 콜백 플로우."""

from __future__ import annotations

import html
import json
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from olligi.core.config import TOKEN_NEVER_EXPIRES
from olligi.providers.base import OlligiError
from olligi.providers.meta_graph import (
    MetaGraphClient,
    is_instagram_login_token,
    sanitize_access_token,
)

REQUIRED_META_SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "pages_show_list",
    "pages_read_engagement",
)

_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_\-])((?:EA|IG)[A-Za-z0-9_\-+=/.|]{25,})")
_URL_TOKEN_RE = re.compile(r"access_token=([^&\s#\"']+)", re.IGNORECASE)
_KEYVAL_RE = re.compile(r"^\s*([A-Za-z가-힣0-9_\- ]+?)\s*[:=]\s*[\"']?([^\"'\r\n]+?)[\"']?\s*$")


def parse_meta_credentials_blob(raw_text: str) -> dict[str, str]:
    """토큰 1개(줄바꿈 포함), URL 콜백, JSON, .env, 혼합 텍스트에서 Meta 자격증명을 자동 파싱한다."""
    text = (raw_text or "").strip()
    out: dict[str, str] = {}
    if not text:
        return out

    # 1) JSON 시도
    if text.startswith("{") and text.endswith("}"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                lower_map = {str(k).lower().strip(): str(v).strip() for k, v in data.items() if v}
                for key in ("access_token", "token", "meta_token", "long_lived_token", "user_token"):
                    if key in lower_map:
                        out["access_token"] = sanitize_access_token(lower_map[key])
                        break
                for key in ("app_id", "client_id", "meta_app_id", "fb_app_id"):
                    if key in lower_map:
                        out["app_id"] = lower_map[key]
                        break
                for key in ("app_secret", "client_secret", "meta_app_secret", "fb_app_secret"):
                    if key in lower_map:
                        out["app_secret"] = lower_map[key]
                        break
                for key in ("ig_user_id", "instagram_user_id", "instagram_business_account_id"):
                    if key in lower_map:
                        out["ig_user_id"] = lower_map[key]
                        break
                if out:
                    return out
        except Exception:
            pass

    # 2) URL / 쿼리 / 프래그먼트의 access_token=... 우선 추출
    um = _URL_TOKEN_RE.search(text)
    if um:
        out["access_token"] = sanitize_access_token(um.group(1))

    # 3) 줄바꿈으로 잘려 복사된 단일 토큰 처리 (base64 '=' 패딩 포함 허용)
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if (
        "access_token" not in out
        and first_line.startswith(("EA", "IG"))
        and not any(ch in text for ch in (":", "{", "}", " "))
    ):
        joined = sanitize_access_token(text)
        if joined.startswith(("EA", "IG")) and len(joined) >= 25:
            out["access_token"] = joined
            return out

    # 4) KEY=VALUE / KEY: VALUE 줄 단위 파싱
    for line in text.splitlines():
        m = _KEYVAL_RE.match(line)
        if not m:
            continue
        k = m.group(1).lower().replace("-", "_").replace(" ", "")
        v = m.group(2).strip()
        if not v:
            continue
        if k in ("access_token", "token", "meta_token", "long_lived_token", "meta_access_token", "토큰"):
            out.setdefault("access_token", sanitize_access_token(v))
        elif k in ("app_id", "client_id", "meta_app_id", "fb_app_id", "appid", "앱id"):
            out.setdefault("app_id", v)
        elif k in ("app_secret", "client_secret", "meta_app_secret", "fb_app_secret", "appsecret", "앱시크릿"):
            out.setdefault("app_secret", v)
        elif k in ("ig_user_id", "instagram_user_id", "igid", "인스타id"):
            out.setdefault("ig_user_id", v)

    # 5) 텍스트 어디든 EA.../IG... 토큰이 있으면 추출
    if "access_token" not in out:
        tm = _TOKEN_RE.search(text)
        if tm:
            out["access_token"] = sanitize_access_token(tm.group(1))

    return out


def resolve_meta_accounts_from_token(
    token: str,
    app_id: str = "",
    app_secret: str = "",
    ig_user_id: str = "",
    api_version: str = "v21.0",
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """토큰 1개(+ 선택 App ID/Secret, IG User ID)로 장기 토큰 교환 및 연결된 모든 인스타 계정을 조회한다."""
    clean_token = sanitize_access_token(token)
    if not clean_token:
        raise OlligiError("Meta 액세스 토큰이 비어 있습니다.")

    active_token = clean_token
    exchanged = False
    expires_at = ""
    note = ""
    ig_login = is_instagram_login_token(clean_token)

    if ig_login:
        if app_secret.strip():
            try:
                ex_client = MetaGraphClient(
                    access_token=clean_token,
                    ig_user_id="",
                    api_version=api_version,
                    http_client=http_client,
                    max_retries=1,
                )
                ex = ex_client.exchange_ig_long_lived_token(app_secret.strip(), clean_token)
                new_tok = str(ex.get("access_token") or "").strip()
                if new_tok:
                    active_token = new_tok
                    exchanged = True
                    secs = int(ex.get("expires_in", 60 * 24 * 3600) or (60 * 24 * 3600))
                    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=secs)).isoformat()
                    note = "Instagram 60일 장기 토큰으로 자동 변환되었습니다."
            except Exception as exc:
                note = f"Instagram 장기 토큰 자동 변환 생략 (원본 토큰 사용): {exc}"
    elif app_id.strip() and app_secret.strip():
        try:
            ex_client = MetaGraphClient(
                access_token=clean_token,
                ig_user_id="",
                api_version=api_version,
                http_client=http_client,
                max_retries=1,
            )
            ex = ex_client.exchange_long_lived_token(app_id.strip(), app_secret.strip(), clean_token)
            new_tok = str(ex.get("access_token") or "").strip()
            if new_tok:
                active_token = new_tok
                exchanged = True
                secs = int(ex.get("expires_in", 60 * 24 * 3600) or (60 * 24 * 3600))
                expires_at = (datetime.now(timezone.utc) + timedelta(seconds=secs)).isoformat()
                note = "60일 장기 토큰으로 자동 변환되었습니다."
        except Exception as exc:
            note = f"장기 토큰 자동 변환 생략 (원본 토큰 사용): {exc}"

    client = MetaGraphClient(
        access_token=active_token,
        ig_user_id="",
        api_version=api_version,
        http_client=http_client,
        max_retries=1,
    )
    accounts = client.discover_all_ig_accounts(
        app_id=app_id,
        app_secret=app_secret,
        explicit_ig_user_id=ig_user_id,
    )
    if not accounts and exchanged and active_token != clean_token:
        orig_client = MetaGraphClient(
            access_token=clean_token,
            ig_user_id="",
            api_version=api_version,
            http_client=http_client,
            max_retries=1,
        )
        retry_accounts = orig_client.discover_all_ig_accounts(
            app_id=app_id,
            app_secret=app_secret,
            explicit_ig_user_id=ig_user_id,
        )
        if retry_accounts:
            accounts = retry_accounts
            active_token = clean_token
            exchanged = False
            expires_at = ""
            note = "변환된 토큰에서 계정이 보이지 않아 원본 토큰으로 연결했습니다."
            client = orig_client

    if not accounts:
        diag = client.diagnose_token_context()
        msg = (
            "연결된 Instagram Professional(비즈니스/크리에이터) 계정을 찾지 못했습니다.\n"
            "• Facebook/Meta 토큰(EA...): Facebook Page 연결 및 권한(pages_show_list, instagram_basic, business_management)을 확인해 주세요.\n"
            "• Instagram Login 토큰(IG...): instagram_business_basic 권한을 확인해 주세요.\n"
            "• 자동 탐색이 제한된 토큰이라면 아래 'Instagram User ID (선택)' 칸에 숫자 ID를 직접 입력하거나 IG_USER_ID=... 를 함께 붙여넣어 주세요."
        )
        if diag:
            msg += f"\n\n[진단 정보] {diag}"
        raise OlligiError(msg)

    # 장기 사용자 토큰에서 나온 Page 토큰은 만료일이 없다. 게시 권한이 확인될 때만 이 토큰으로 저장한다.
    for acc in accounts:
        page_token = str(acc.pop("page_token", "") or "")
        if not (exchanged and page_token):
            continue
        page_client = MetaGraphClient(
            access_token=page_token,
            ig_user_id=acc["ig_user_id"],
            api_version=api_version,
            http_client=http_client,
            max_retries=1,
        )
        if page_client.can_publish():
            acc["access_token"] = page_client.access_token
            acc["expires_at"] = TOKEN_NEVER_EXPIRES
        else:
            acc["access_token"] = active_token
            acc["expires_at"] = expires_at
    return {
        "access_token": active_token,
        "app_id": app_id.strip(),
        "app_secret": app_secret.strip(),
        "expires_at": expires_at,
        "exchanged": exchanged,
        "accounts": accounts,
        "note": note,
    }


def _html_page(title: str, body: str, ok: bool = True) -> bytes:
    color = "#10b981" if ok else "#ef4444"
    page = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo',sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;background:#f4f5f9;color:#0f172a;}}
.card{{background:#fff;padding:36px 42px;border-radius:18px;box-shadow:0 12px 32px rgba(15,23,42,.08);text-align:center;max-width:440px;}}
.dot{{width:52px;height:52px;border-radius:26px;background:{color};color:#fff;font-size:26px;line-height:52px;margin:0 auto 14px;font-weight:700;}}
h1{{font-size:20px;margin:0 0 8px;}}p{{font-size:14px;color:#475569;margin:0;line-height:1.6;}}
</style></head>
<body><div class="card"><div class="dot">{'✓' if ok else '!'}</div><h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></div></body></html>"""
    return page.encode("utf-8")


class MetaOAuthLocalFlow:
    """로컬 루프백 콜백 서버 기반 1-클릭 Meta/Instagram OAuth 로그인 플로우."""

    def __init__(self) -> None:
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    @staticmethod
    def build_auth_url(
        app_id: str,
        redirect_uri: str,
        state: str,
        api_version: str = "v21.0",
    ) -> str:
        ver = api_version.strip("/")
        params = {
            "client_id": app_id.strip(),
            "redirect_uri": redirect_uri,
            "state": state,
            "response_type": "code",
            "scope": ",".join(REQUIRED_META_SCOPES),
        }
        return f"https://www.facebook.com/{ver}/dialog/oauth?{urlencode(params)}"

    def run(
        self,
        app_id: str,
        app_secret: str,
        open_url_fn: Callable[[str], None],
        port: int = 8765,
        timeout_seconds: int = 180,
        api_version: str = "v21.0",
        http_client: httpx.Client | None = None,
    ) -> dict[str, Any]:
        app_id = app_id.strip()
        app_secret = app_secret.strip()
        if not app_id or not app_secret:
            raise OlligiError("1-클릭 로그인에는 Meta App ID와 App Secret이 필요합니다.")

        self._cancel_event.clear()
        expected_state = secrets.token_urlsafe(18)
        result_box: dict[str, str] = {}
        done_event = threading.Event()

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                state = (qs.get("state") or [""])[0]
                code = (qs.get("code") or [""])[0]
                err = (qs.get("error_description") or qs.get("error") or [""])[0]

                if state != expected_state:
                    result_box["error"] = "OAuth state 검증에 실패했습니다 (CSRF 보호)."
                    body = _html_page("인증 검증 실패", result_box["error"], ok=False)
                    self.send_response(400)
                elif err:
                    result_box["error"] = f"Meta 로그인 취소 또는 오류: {err}"
                    body = _html_page("로그인 오류", result_box["error"], ok=False)
                    self.send_response(400)
                elif not code:
                    result_box["error"] = "응답에 인증 코드(code)가 없습니다."
                    body = _html_page("인증 코드 누락", result_box["error"], ok=False)
                    self.send_response(400)
                else:
                    result_box["code"] = code
                    body = _html_page(
                        "Meta 계정 인증 완료",
                        "이 브라우저 창을 닫고 올리기도우미 앱으로 돌아가 연결할 인스타그램 계정을 선택해 주세요.",
                        ok=True,
                    )
                    self.send_response(200)

                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done_event.set()

        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        except OSError as exc:
            raise OlligiError(
                f"로그인 응답을 받을 포트({port})를 다른 프로그램이 쓰고 있습니다. "
                "진행 중인 다른 로그인 창이나 프로그램을 닫고 다시 시도해 주세요."
            ) from exc
        actual_port = server.server_address[1]
        redirect_uri = f"http://localhost:{actual_port}/callback"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            auth_url = self.build_auth_url(app_id, redirect_uri, expected_state, api_version=api_version)
            open_url_fn(auth_url)

            deadline = datetime.now(timezone.utc) + timedelta(seconds=timeout_seconds)
            while not done_event.is_set():
                if self._cancel_event.is_set():
                    raise OlligiError("사용자가 1-클릭 메타 로그인을 취소했습니다.")
                if datetime.now(timezone.utc) >= deadline:
                    raise OlligiError("Meta 로그인 응답 대기 시간이 초과되었습니다.")
                done_event.wait(0.25)

            if "error" in result_box:
                raise OlligiError(result_box["error"])

            code = result_box["code"]
            client = MetaGraphClient(
                access_token="",
                ig_user_id="",
                api_version=api_version,
                http_client=http_client,
                max_retries=1,
            )
            short_res = client.exchange_code_for_token(app_id, app_secret, redirect_uri, code)
            short_tok = str(short_res.get("access_token") or "").strip()
            if not short_tok:
                raise OlligiError("인증 코드를 액세스 토큰으로 교환하지 못했습니다.")

            return resolve_meta_accounts_from_token(
                token=short_tok,
                app_id=app_id,
                app_secret=app_secret,
                api_version=api_version,
                http_client=http_client,
            )
        finally:
            server.shutdown()
            server.server_close()
