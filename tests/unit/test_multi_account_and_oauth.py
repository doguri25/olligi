"""v1.2.0 테스트: 다중 인스타·메타 계정 프로필, 스마트 파서, 로컬 OAuth 콜백, DB 마이그레이션, UI 연동."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from PIL import Image

from olligi.core.config import AccountProfile, AppConfig
from olligi.core.models import JobStatus, MediaType, PublishResult
from olligi.core.pipeline import PublishPipeline
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.providers.base import OlligiError
from olligi.providers.meta_oauth import (
    MetaOAuthLocalFlow,
    parse_meta_credentials_blob,
    resolve_meta_accounts_from_token,
)
from olligi.storage.database import Database
from olligi.storage.repositories import DirectPostRepository, JobRepository, LogRepository
from olligi.storage.secrets import META_LONG_LIVED_TOKEN, SecretStore


def test_parse_meta_credentials_blob_formats():
    # 1) 토큰 1개만
    tok = "EAABsbCS1iHgBO1234567890abcdefghij"
    assert parse_meta_credentials_blob(tok)["access_token"] == tok

    # 2) JSON
    parsed_json = parse_meta_credentials_blob(
        '{"app_id": "12345", "app_secret": "sec999", "access_token": "EAAB111222333444555666777888999"}'
    )
    assert parsed_json["app_id"] == "12345"
    assert parsed_json["app_secret"] == "sec999"
    assert parsed_json["access_token"].startswith("EAAB111")

    # 3) .env / 혼합 텍스트
    parsed_env = parse_meta_credentials_blob(
        "META_APP_ID=987654\nAPP_SECRET=mysecret\n토큰: EAABzzzz999988887777666655554444"
    )
    assert parsed_env["app_id"] == "987654"
    assert parsed_env["app_secret"] == "mysecret"
    assert parsed_env["access_token"].startswith("EAABzzzz")

    # 4) Instagram Login 토큰(IGAA...) 및 '-' / '_' 포함 토큰
    ig_tok = "IGAAR123456_7890-abcdefGHIJKLMNOPQRSTUVWXYZ"
    assert parse_meta_credentials_blob(ig_tok)["access_token"] == ig_tok
    ea_dash = "EAABsbCS1iHg-BO_1234567890abcdefghij"
    assert parse_meta_credentials_blob(ea_dash)["access_token"] == ea_dash


@respx.mock
def test_resolve_meta_accounts_from_token_and_exchange():
    base = "https://graph.facebook.com/v21.0"
    respx.get(f"{base}/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": "LONG_TOK_ABC", "expires_in": 5184000})
    )
    respx.get(f"{base}/me/accounts").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "p1",
                        "name": "브랜드 페이지",
                        "instagram_business_account": {"id": "ig1", "username": "eueuruaa", "name": "으으"},
                    },
                    {
                        "id": "p2",
                        "name": "서브 페이지",
                        "instagram_business_account": {"id": "ig2", "username": "brand_sub", "name": "서브"},
                    },
                ]
            },
        )
    )
    res = resolve_meta_accounts_from_token("SHORT_TOK", app_id="111", app_secret="sec")
    assert res["exchanged"] is True
    assert res["access_token"] == "LONG_TOK_ABC"
    assert res["expires_at"]
    assert [a["username"] for a in res["accounts"]] == ["eueuruaa", "brand_sub"]


@respx.mock
def test_discover_page_token_and_connected_ig_account():
    base = "https://graph.facebook.com/v21.0"
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "page_77",
                "name": "내 페이지",
                "connected_instagram_account": {"id": "ig_77", "username": "connected_user", "name": "연결됨"},
            },
        )
    )
    res = resolve_meta_accounts_from_token("EAABpageTOKEN12345678901234567890")
    assert len(res["accounts"]) == 1
    assert res["accounts"][0]["ig_user_id"] == "ig_77"
    assert res["accounts"][0]["username"] == "connected_user"
    assert res["accounts"][0]["page_id"] == "page_77"


@respx.mock
def test_discover_instagram_login_token_and_publish_routing():
    from olligi.providers.meta_graph import MetaGraphClient

    ig_base = "https://graph.instagram.com/v21.0"
    respx.get(f"{ig_base}/me").mock(
        return_value=httpx.Response(
            200,
            json={"id": "app_scoped_1", "user_id": "1784140000123", "username": "ig_login_user", "name": "IG 로그인"},
        )
    )
    res = resolve_meta_accounts_from_token("IGAARloginTOKEN12345678901234567890")
    assert res["exchanged"] is False
    assert res["accounts"][0]["ig_user_id"] == "1784140000123"
    assert res["accounts"][0]["username"] == "ig_login_user"

    # 게시 호출도 graph.instagram.com 으로 자동 라우팅되는지 검증
    respx.post(f"{ig_base}/1784140000123/media").mock(return_value=httpx.Response(200, json={"id": "c_1"}))
    respx.get(f"{ig_base}/c_1").mock(return_value=httpx.Response(200, json={"status_code": "FINISHED"}))
    respx.post(f"{ig_base}/1784140000123/media_publish").mock(return_value=httpx.Response(200, json={"id": "m_1"}))
    respx.get(f"{ig_base}/m_1").mock(return_value=httpx.Response(200, json={"permalink": "https://ig.me/m_1"}))

    client = MetaGraphClient(
        access_token="IGAARloginTOKEN12345678901234567890",
        ig_user_id="1784140000123",
        sleep_fn=lambda _: None,
    )
    assert client.is_ig_login is True
    pub = client.publish_single_image("https://cdn.example.com/a.jpg", "hello")
    assert pub.ig_media_id == "m_1"


@respx.mock
def test_discover_business_system_user_and_granular_scopes():
    base = "https://graph.facebook.com/v21.0"
    ig_base = "https://graph.instagram.com/v21.0"

    # 1) Business Portfolio / System User (me/businesses -> owned_instagram_accounts)
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me").mock(return_value=httpx.Response(200, json={"id": "sys_1", "name": "System User"}))
    respx.get(f"{base}/me/instagram_accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/assigned_pages").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/businesses").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "biz_1",
                        "name": "내 비즈니스",
                        "owned_instagram_accounts": {"data": [{"id": "ig_biz_1", "username": "biz_ig"}]},
                    }
                ]
            },
        )
    )
    res_biz = resolve_meta_accounts_from_token("EAABsysTOKEN12345678901234567890")
    assert res_biz["accounts"][0]["ig_user_id"] == "ig_biz_1"
    assert res_biz["accounts"][0]["username"] == "biz_ig"

    # 2) debug_token granular_scopes (target_ids)
    respx.reset()
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me").mock(return_value=httpx.Response(200, json={"id": "u_1", "name": "User"}))
    respx.get(f"{base}/me/instagram_accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/assigned_pages").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/businesses").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/debug_token").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "granular_scopes": [
                        {"scope": "instagram_basic", "target_ids": ["1784149999"]},
                    ]
                }
            },
        )
    )
    respx.get(f"{base}/1784149999").mock(
        return_value=httpx.Response(200, json={"id": "1784149999", "username": "granular_ig"})
    )
    respx.get(f"{ig_base}/me").mock(return_value=httpx.Response(400, json={"error": {"code": 100, "message": "no"}}))
    res_gran = resolve_meta_accounts_from_token("EAABgranTOKEN12345678901234567890")
    assert res_gran["accounts"][0]["ig_user_id"] == "1784149999"
    assert res_gran["accounts"][0]["username"] == "granular_ig"


@respx.mock
def test_discover_explicit_ig_user_id_fallback():
    base = "https://graph.facebook.com/v21.0"
    ig_base = "https://graph.instagram.com/v21.0"
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me").mock(return_value=httpx.Response(200, json={"id": "u_2", "name": "User"}))
    respx.get(f"{base}/me/assigned_pages").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/businesses").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/debug_token").mock(return_value=httpx.Response(200, json={"data": {}}))
    respx.get(f"{ig_base}/me").mock(return_value=httpx.Response(400, json={"error": {"code": 100, "message": "no"}}))
    respx.get(f"{base}/1784145555").mock(
        return_value=httpx.Response(200, json={"id": "1784145555", "username": "direct_ig_user"})
    )
    res = resolve_meta_accounts_from_token("EAABdirectTOKEN12345678901234567890", ig_user_id="1784145555")
    assert res["accounts"][0]["ig_user_id"] == "1784145555"
    assert res["accounts"][0]["username"] == "direct_ig_user"


def test_capture_token_from_real_chrome_modes(monkeypatch):
    import threading

    from olligi.browser.chrome_manager import ChromeManager
    from olligi.browser.meta_setup import MetaSetupAssistant
    from olligi.core.config import ChromeConfig
    from olligi.providers.base import ProviderUnavailableError

    chrome = ChromeManager(ChromeConfig())
    assistant = MetaSetupAssistant(chrome)

    opened: list[str] = []
    monkeypatch.setattr(chrome, "is_cdp_alive", lambda timeout=1.5: False)
    monkeypatch.setattr(chrome, "open_in_real_chrome", lambda url: opened.append(url) or True)
    monkeypatch.setattr(
        chrome,
        "run_with_page",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("run_with_page should not be called in real Chrome mode")),
    )
    monkeypatch.setattr("olligi.browser.meta_setup._try_read_macos_chrome_explorer_token", lambda: (None, False))

    # 1) 기존 클립보드 값은 무시하고 새로 복사된 IGAA... 토큰 즉시 감지
    stale = "EAABstaleTOKEN1111111111111111111111"
    fresh = "IGAARfreshTOKEN222222222222222222222"
    seq = iter([stale, stale, fresh])
    res_clip = assistant.capture_token_from_graph_explorer(
        timeout_seconds=5,
        use_real_chrome=True,
        clipboard_reader=lambda: next(seq, fresh),
        poll_interval=0.01,
    )
    assert opened and "developers.facebook.com/tools/explorer" in opened[0]
    assert res_clip == {"access_token": fresh, "source": "chrome_clipboard"}

    # 2) macOS AppleScript DOM 스캔으로 EA... 토큰 직접 감지
    ea_dom = "EAABdomTOKEN33333333333333333333333"
    monkeypatch.setattr("olligi.browser.meta_setup.platform.system", lambda: "Darwin")
    monkeypatch.setattr("olligi.browser.meta_setup._try_read_macos_chrome_explorer_token", lambda: (ea_dom, True))
    res_dom = assistant.capture_token_from_graph_explorer(
        timeout_seconds=5,
        use_real_chrome=True,
        clipboard_reader=lambda: "",
        poll_interval=0.01,
    )
    assert res_dom == {"access_token": ea_dom, "source": "chrome_applescript"}

    # 3) 취소 이벤트 발생 시 즉시 중단
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr("olligi.browser.meta_setup._try_read_macos_chrome_explorer_token", lambda: (None, False))
    with pytest.raises(ProviderUnavailableError, match="취소"):
        assistant.capture_token_from_graph_explorer(
            timeout_seconds=5,
            use_real_chrome=True,
            cancel_event=cancel,
            clipboard_reader=lambda: "",
            poll_interval=0.01,
        )


@respx.mock
def test_cross_host_190_does_not_mask_valid_fb_token():
    from olligi.providers.base import TokenExpiredError

    base = "https://graph.facebook.com/v21.0"
    ig_base = "https://graph.instagram.com/v21.0"
    respx.get(f"{base}/me/accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me").mock(return_value=httpx.Response(200, json={"id": "u1", "name": "Valid User"}))
    respx.get(f"{base}/me/instagram_accounts").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/assigned_pages").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/me/businesses").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{base}/debug_token").mock(return_value=httpx.Response(200, json={"data": {}}))
    respx.get(f"{base}/me/permissions").mock(
        return_value=httpx.Response(200, json={"data": [{"permission": "instagram_basic", "status": "granted"}]})
    )
    respx.get(f"{ig_base}/me").mock(
        return_value=httpx.Response(
            400,
            json={"error": {"code": 190, "message": "Invalid OAuth access token - Cannot parse access token"}},
        )
    )

    # 1) ig_user_id 없이 조회: TokenExpiredError(190)가 아니라 진단 포함 OlligiError를 반환해야 함
    with pytest.raises(OlligiError) as exc_info:
        resolve_meta_accounts_from_token("EAABvalidFBTOKEN12345678901234567890")
    assert not isinstance(exc_info.value, TokenExpiredError)
    assert "진단 정보" in str(exc_info.value)
    assert "Valid User" in str(exc_info.value)

    # 2) 명시적 ig_user_id가 있으면 최우선 조회로 즉시 성공
    respx.get(f"{base}/1784140001").mock(
        return_value=httpx.Response(200, json={"id": "1784140001", "username": "eueuruaa"})
    )
    res_ok = resolve_meta_accounts_from_token("EAABvalidFBTOKEN12345678901234567890", ig_user_id="1784140001")
    assert res_ok["accounts"][0]["ig_user_id"] == "1784140001"
    assert res_ok["accounts"][0]["username"] == "eueuruaa"


@respx.mock
def test_subfield_fallback_and_page_access_token_discovery():
    base = "https://graph.facebook.com/v21.0"
    call_count = 0

    def _me_accounts_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return httpx.Response(
                400,
                json={"error": {"code": 100, "message": "Tried accessing nonexisting field"}},
            )
        return httpx.Response(
            200,
            json={"data": [{"id": "p_1", "name": "내 페이지", "access_token": "PAGE_TOK_1"}]},
        )

    respx.get(f"{base}/me/accounts").mock(side_effect=_me_accounts_handler)
    respx.get(f"{base}/p_1").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "p_1",
                "name": "내 페이지",
                "instagram_business_account": {"id": "ig_p1", "username": "page_tok_ig"},
            },
        )
    )
    res = resolve_meta_accounts_from_token("EAABuserTOKEN12345678901234567890")
    assert call_count == 2
    assert res["accounts"][0]["ig_user_id"] == "ig_p1"
    assert res["accounts"][0]["username"] == "page_tok_ig"


def test_sanitize_wrapped_and_url_access_token():
    from olligi.providers.meta_graph import sanitize_access_token

    expected = "EAABsbCS1iHgBO1234567890abcdef+ghi/jkl=ZD"
    assert sanitize_access_token(f"Bearer {expected}") == expected
    assert sanitize_access_token(f'"{expected}",') == expected
    assert sanitize_access_token("EAABsbCS1iHgBO1234567890\nabcdef+ghi/jkl=ZD") == expected
    assert (
        parse_meta_credentials_blob("EAABsbCS1iHgBO1234567890\nabcdef+ghi/jkl=ZD")["access_token"]
        == expected
    )
    url_blob = "https://localhost/callback#access_token=EAABurlTOKEN12345678901234567890&expires_in=5184000"
    assert parse_meta_credentials_blob(url_blob)["access_token"] == "EAABurlTOKEN12345678901234567890"


@respx.mock
def test_meta_oauth_local_flow_callback_and_csrf():
    base = "https://graph.facebook.com/v21.0"
    respx.get(f"{base}/oauth/access_token").mock(
        side_effect=[
            httpx.Response(200, json={"access_token": "SHORT_CODE_TOK"}),
            httpx.Response(200, json={"access_token": "LONG_OAUTH_TOK", "expires_in": 5184000}),
        ]
    )
    respx.get(f"{base}/me/accounts").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "p1",
                        "name": "메인 페이지",
                        "instagram_business_account": {"id": "ig_99", "username": "oauth_acc"},
                    }
                ]
            },
        )
    )

    flow = MetaOAuthLocalFlow()

    import urllib.error
    import urllib.request

    def _simulate_browser(auth_url: str) -> None:
        qs = parse_qs(urlparse(auth_url).query)
        redirect_uri = qs["redirect_uri"][0]
        state = qs["state"][0]
        # 정상 콜백 호출 (respx가 가로채지 않도록 표준 urllib로 실제 루프백 서버 호출)
        with urllib.request.urlopen(f"{redirect_uri}?code=GOOD_CODE&state={state}", timeout=5.0) as resp:
            assert resp.status == 200

    res = flow.run(
        app_id="123",
        app_secret="sec",
        open_url_fn=_simulate_browser,
        port=0,
        timeout_seconds=10,
    )
    assert res["access_token"] == "LONG_OAUTH_TOK"
    assert res["accounts"][0]["username"] == "oauth_acc"

    # CSRF state 불일치 차단 검증
    def _simulate_bad_state(auth_url: str) -> None:
        qs = parse_qs(urlparse(auth_url).query)
        redirect_uri = qs["redirect_uri"][0]
        with pytest.raises(urllib.error.HTTPError) as err_info:
            urllib.request.urlopen(f"{redirect_uri}?code=GOOD_CODE&state=WRONG_STATE", timeout=5.0)
        assert err_info.value.code == 400

    with pytest.raises(OlligiError, match="CSRF"):
        flow.run(
            app_id="123",
            app_secret="sec",
            open_url_fn=_simulate_bad_state,
            port=0,
            timeout_seconds=10,
        )


def test_account_config_secrets_isolation_and_db_migration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))

    cfg = AppConfig()
    cfg.ensure_default_account()
    p1 = AccountProfile(id="acc_a", username="alpha", ig_user_id="101", watermark_text="@alpha")
    p2 = AccountProfile(id="acc_b", username="beta", ig_user_id="202", watermark_text="@beta")
    cfg.upsert_account(p1, set_active=True)
    cfg.upsert_account(p2, set_active=False)
    assert cfg.get_active_account().id == "acc_a"
    assert cfg.instagram.target_username == "alpha"

    cfg.set_active_account("acc_b")
    assert cfg.instagram.target_username == "beta"
    assert cfg.remove_account("acc_b") is True
    assert cfg.get_active_account().id in ("default", "acc_a")

    store = SecretStore(use_memory=True)
    store.set(META_LONG_LIVED_TOKEN, "LEGACY_GLOBAL_TOK")
    store.set_account_secret("acc_a", "meta_token", "TOK_A")
    store.set_account_secret("acc_b", "meta_token", "TOK_B")
    assert store.get_account_secret("default", "meta_token", fallback_global_key=META_LONG_LIVED_TOKEN) == "LEGACY_GLOBAL_TOK"
    assert store.get_account_secret("acc_a", "meta_token", fallback_global_key=META_LONG_LIVED_TOKEN) == "TOK_A"
    assert store.get_account_secret("acc_b", "meta_token", fallback_global_key=META_LONG_LIVED_TOKEN) == "TOK_B"

    # 구 버전 direct_posts(account_id 컬럼 없음) DB 마이그레이션 + 계정별 publish_direct_post 라우팅
    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE direct_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                caption_text TEXT NOT NULL DEFAULT '',
                media_paths_json TEXT NOT NULL,
                media_type TEXT NOT NULL DEFAULT 'IMAGE',
                compose_mode TEXT NOT NULL DEFAULT 'MODE_1',
                aspect_ratio TEXT NOT NULL DEFAULT '4:5',
                template_path TEXT,
                headline_text TEXT,
                scheduled_at TEXT,
                sync_to_drive INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'SCHEDULED',
                ig_media_id TEXT,
                ig_permalink TEXT,
                last_error TEXT,
                published_at TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.commit()

    db = Database(db_path)
    with db.connect() as conn:
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(direct_posts)").fetchall()}
        assert "account_id" in cols

    img = tmp_path / "img.jpg"
    Image.new("RGB", (800, 1000), (10, 20, 30)).save(img)
    direct_repo = DirectPostRepository(db)
    pid = direct_repo.create(
        account_id="acc_b",
        title="계정B 게시물",
        caption_text="hello #test",
        media_paths=[str(img)],
    )
    used_accounts: list[str] = []

    class _Host:
        def publish_temp(self, path, mime_type="image/jpeg"):
            return "https://cdn.example.com/1.jpg", "h1"

        def cleanup(self, h):
            return None

    class _Meta:
        def publish_single_image(self, url, caption):
            return PublishResult(ig_media_id="IG_ACC_B", media_type=MediaType.IMAGE)

    pipeline = PublishPipeline(
        config=cfg,
        drive_client=None,
        ai_orchestrator=AIOrchestrator({}, {}, [], []),
        meta_client_factory=lambda aid=None: (used_accounts.append(str(aid)) or _Meta()),
        job_repo=JobRepository(db),
        log_repo=LogRepository(db),
        media_host_factory=lambda _: _Host(),
        direct_post_repo=direct_repo,
    )
    rep = pipeline.publish_direct_post(pid, dry_run=False)
    assert rep.status == JobStatus.COMPLETED
    assert used_accounts == ["acc_b"]


def test_ui_multi_account_connect_switch_and_compose(tmp_path: Path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path))
    monkeypatch.setenv("OLLIGI_INMEMORY_KEYRING", "1")

    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.main_window import MainWindow
    from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    ctx = AppContext()
    ctx.scheduler.start()
    try:
        dlg = AccountConnectDialog(ctx)
        saved = dlg.apply_discovered_accounts(
            {
                "access_token": "TOK_MULTI",
                "app_id": "APP_1",
                "app_secret": "SEC_1",
                "expires_at": "",
                "accounts": [
                    {"username": "brand_one", "ig_user_id": "1111", "page_id": "p1", "page_name": "원페이지"},
                    {"username": "brand_two", "ig_user_id": "2222", "page_id": "p2", "page_name": "투페이지"},
                ],
            },
            selected_indices=[0, 1],
        )
        assert [p.username for p in saved] == ["brand_one", "brand_two"]

        win = MainWindow(ctx)
        assert win.account_combo.count() >= 3  # default + 2 added
        win._refresh_all()

        # Compose 화면에서 brand_two 선택 후 예약 저장
        sample = tmp_path / "p.jpg"
        Image.new("RGB", (800, 1000), (80, 90, 200)).save(sample)
        idx_two = win.compose_view.cb_account.findData(saved[1].id)
        assert idx_two >= 0
        win.compose_view.cb_account.setCurrentIndex(idx_two)
        win.compose_view.ed_title.setText("서브 계정 예약")
        win.compose_view.add_media_files([sample])
        post_id = win.compose_view.create_post_record(publish_now=False)
        assert post_id is not None
        assert ctx.direct_repo.get(post_id)["account_id"] == saved[1].id
        win.close()
    finally:
        ctx.scheduler.stop()
