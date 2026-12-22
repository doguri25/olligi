"""간편 Meta / Instagram 계정 연결 다이얼로그 (Chrome 자동 가져오기 / 스마트 붙여넣기 · 파일 / 1-클릭 OAuth)."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.config import TOKEN_NEVER_EXPIRES, AccountProfile
from olligi.core.links import (
    META_APPS_CONSOLE_URL,
    META_GRAPH_EXPLORER_URL,
    META_TOKEN_DEBUGGER_URL,
)
from olligi.providers.meta_oauth import (
    MetaOAuthLocalFlow,
    parse_meta_credentials_blob,
    resolve_meta_accounts_from_token,
)
from olligi.ui.icons import set_themed_icon, svg_icon, theme_icon_color
from olligi.ui.widgets.flow_layout import FlowLayout
from olligi.ui.widgets.link_helpers import make_link_button, with_link_buttons
from olligi.ui.widgets.view_helpers import scrollable


class _OAuthWorker(QThread):
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, flow: MetaOAuthLocalFlow, ctx: AppContext, app_id: str, app_secret: str, port: int) -> None:
        super().__init__()
        self.flow = flow
        self.ctx = ctx
        self.app_id = app_id
        self.app_secret = app_secret
        self.port = port

    def run(self) -> None:
        try:
            res = self.flow.run(
                app_id=self.app_id,
                app_secret=self.app_secret,
                open_url_fn=self.ctx.chrome.open_in_real_chrome,  # 이미 로그인된 브라우저라 허용만 누르면 된다
                port=self.port,
                api_version=self.ctx.config.instagram.graph_api_version,
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class _SmartLookupWorker(QThread):
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, token: str, app_id: str, app_secret: str, api_version: str, ig_user_id: str = "") -> None:
        super().__init__()
        self.token = token
        self.app_id = app_id
        self.app_secret = app_secret
        self.api_version = api_version
        self.ig_user_id = ig_user_id

    def run(self) -> None:
        try:
            res = resolve_meta_accounts_from_token(
                token=self.token,
                app_id=self.app_id,
                app_secret=self.app_secret,
                ig_user_id=self.ig_user_id,
                api_version=self.api_version,
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


# Chrome 탭 실행 방식: 자동 조작(App ID · Secret · 토큰 모두) / 사용 중인 Chrome 토큰 감지만
CAPTURE_AUTO_CHROME = "auto_chrome"
CAPTURE_AUTO_BUILTIN = "auto_builtin"
CAPTURE_WATCH_REAL = "watch_real"


class _ExplorerCaptureWorker(QThread):
    finished_ok = Signal(dict)
    failed = Signal(str)
    status_changed = Signal(str)
    creds_collected = Signal(dict)

    def __init__(
        self,
        ctx: AppContext,
        app_id: str,
        app_secret: str,
        mode: str = CAPTURE_AUTO_CHROME,
        cancel_event: threading.Event | None = None,
    ) -> None:
        super().__init__()
        self.ctx = ctx
        self.app_id = app_id
        self.app_secret = app_secret
        self.mode = mode
        self.cancel_event = cancel_event

    def run(self) -> None:
        api_version = self.ctx.config.instagram.graph_api_version
        try:
            if self.mode == CAPTURE_WATCH_REAL:
                found = self.ctx.meta_setup.capture_token_from_graph_explorer(
                    timeout_seconds=180,
                    use_real_chrome=True,
                    cancel_event=self.cancel_event,
                    status_callback=self.status_changed.emit,
                )
                found.update(app_id=self.app_id, app_secret=self.app_secret)
            else:
                found = self.ctx.meta_setup.auto_collect_meta_credentials(
                    use_builtin=(self.mode == CAPTURE_AUTO_BUILTIN),
                    known_app_id=self.app_id,
                    known_app_secret=self.app_secret,
                    api_version=api_version,
                    cancel_event=self.cancel_event,
                    status_callback=self.status_changed.emit,
                )
                self.creds_collected.emit(found)
            self.status_changed.emit("토큰 확보 · 연결된 인스타 계정 조회 중…")
            res = resolve_meta_accounts_from_token(
                token=found["access_token"],
                app_id=found.get("app_id", ""),
                app_secret=found.get("app_secret", ""),
                api_version=api_version,
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class AccountConnectDialog(QDialog):
    """다른 인스타·메타 계정을 최소 입력으로 추가·갱신하는 3-Way 마법사."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._flow = MetaOAuthLocalFlow()
        self._capture_cancel = threading.Event()
        self._worker: QThread | None = None
        self._cancelled = False
        self._watching_clipboard = False
        creds = ctx.get_account_meta_credentials()
        self._saved_app_id = creds["app_id"]
        self._saved_app_secret = creds["app_secret"]
        self._last_result: dict[str, Any] | None = None
        self.added_profiles: list[AccountProfile] = []

        self.setWindowTitle("간편 인스타그램 · 메타 계정 연결")
        self.resize(760, 740)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)

        title = QLabel("간편 계정 연결 (다중 인스타 · 메타 계정)")
        title.setObjectName("PageTitle")
        desc = QLabel(
            "세 가지 방법 중 하나만 쓰면 됩니다. 토큰을 찾으면 연결된 인스타그램 계정이 아래에 나타납니다."
        )
        desc.setObjectName("MutedText")
        desc.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(desc)

        fg = theme_icon_color(ctx.config.ui.theme, "accent")
        self.tabs = QTabWidget()
        self.tabs.addTab(scrollable(self._build_explorer_tab()), svg_icon("browser", fg, 18), "Chrome 자동 가져오기")
        self.tabs.addTab(scrollable(self._build_smart_paste_tab()), svg_icon("clipboard", fg, 18), "토큰 복사 · 붙여넣기")
        self.tabs.addTab(scrollable(self._build_oauth_tab()), svg_icon("bolt", fg, 18), "1-클릭 메타 로그인")
        root.addWidget(self.tabs, 3)

        # 결과 목록 카드
        res_card = QFrame()
        res_card.setObjectName("Card")
        rl = QVBoxLayout(res_card)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        rh = QHBoxLayout()
        rl_title = QLabel("발견된 인스타그램 계정 (추가할 계정 체크)")
        rl_title.setObjectName("SectionTitle")
        self.lbl_status = QLabel("조회 대기 중")
        self.lbl_status.setObjectName("BadgeInfo")
        rh.addWidget(rl_title)
        rh.addStretch()
        rh.addWidget(self.lbl_status, 0, Qt.AlignmentFlag.AlignVCenter)
        rl.addLayout(rh)

        self.account_list = QListWidget()
        self.account_list.setMinimumHeight(90)
        rl.addWidget(self.account_list)
        root.addWidget(res_card, 1)

        btn_row = QHBoxLayout()
        self.btn_cancel_op = QPushButton("진행 취소")
        self.btn_cancel_op.setObjectName("SecondaryBtn")
        self.btn_cancel_op.setEnabled(False)
        self.btn_cancel_op.clicked.connect(self._cancel_flow)
        btn_close = QPushButton("닫기")
        btn_close.setObjectName("SecondaryBtn")
        btn_close.clicked.connect(self.reject)
        self.btn_apply = QPushButton("  선택한 계정 추가하기")
        self.btn_apply.setObjectName("PrimaryBtn")
        self.btn_apply.setIcon(svg_icon("check", "#ffffff", 18))
        self.btn_apply.setIconSize(QSize(18, 18))
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self._on_apply_clicked)
        btn_row.addWidget(self.btn_cancel_op)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        btn_row.addWidget(self.btn_apply)
        root.addLayout(btn_row)

    def _build_smart_paste_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        hint = QLabel(
            "가장 간단한 방법입니다. Facebook 페이지와 App Secret이 없어도 됩니다. (인스타그램 프로페셔널 계정 필요)\n"
            "1. 아래 버튼으로 Meta 앱 콘솔을 열고 앱을 고릅니다. 앱이 없으면 먼저 만듭니다.\n"
            "2. 왼쪽 메뉴 Instagram → API setup with Instagram business login → Generate token을 누릅니다.\n"
            "3. 토큰을 복사하고 이 창으로 돌아오면 자동으로 연결합니다."
        )
        hint.setObjectName("MutedText")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        btn_ig = QPushButton("  Instagram 토큰 발급 열기")
        btn_ig.setObjectName("PrimaryBtn")
        set_themed_icon(btn_ig, "external_link", "on_primary")
        btn_ig.clicked.connect(self._start_instagram_connect)
        theme = self.ctx.config.ui.theme
        ig_row = FlowLayout()
        ig_row.addWidget(btn_ig)
        ig_row.addWidget(make_link_button("Graph API Explorer", META_GRAPH_EXPLORER_URL, theme=theme))
        ig_row.addWidget(make_link_button("토큰 검사", META_TOKEN_DEBUGGER_URL, theme=theme))
        lay.addLayout(ig_row)

        self.ed_blob = QPlainTextEdit()
        self.ed_blob.setPlaceholderText(
            "직접 붙여넣기: 토큰(IG… / EA…) 하나 또는 .env / JSON 내용 전체"
        )
        self.ed_blob.setFixedHeight(60)
        lay.addWidget(self.ed_blob)

        self.ed_smart_ig_id = QLineEdit()
        self.ed_smart_ig_id.setPlaceholderText("Instagram User ID (선택 · 자동 조회가 안 될 때만 숫자 ID 입력)")
        lay.addWidget(self.ed_smart_ig_id)

        row = FlowLayout()
        btn_clip = QPushButton("  클립보드 붙여넣기")
        btn_clip.setObjectName("SecondaryBtn")
        set_themed_icon(btn_clip, "clipboard", theme=theme)
        btn_clip.clicked.connect(self._paste_from_clipboard)
        btn_file = QPushButton("  파일 불러오기")
        btn_file.setObjectName("SecondaryBtn")
        set_themed_icon(btn_file, "plus", theme=theme)
        btn_file.setToolTip(".env / .json / .txt 파일에서 토큰 · App ID · App Secret · IG ID를 읽어 바로 조회합니다.")
        btn_file.clicked.connect(self._load_from_file)
        btn_lookup = QPushButton("  계정 조회")
        btn_lookup.setObjectName("SecondaryBtn")
        set_themed_icon(btn_lookup, "search", "accent", theme=theme)
        btn_lookup.clicked.connect(self._start_smart_lookup)
        row.addWidget(btn_clip)
        row.addWidget(btn_file)
        row.addWidget(btn_lookup)
        lay.addLayout(row)
        return w

    def _build_oauth_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)
        form = QFormLayout()
        self.ed_oauth_app_id = QLineEdit(self._saved_app_id)
        self.ed_oauth_app_id.setPlaceholderText("Meta App ID")
        self.ed_oauth_secret = QLineEdit(self._saved_app_secret)
        self.ed_oauth_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_oauth_secret.setPlaceholderText("Meta App Secret (60일 장기 토큰 자동 변환)")
        self.sp_oauth_port = QSpinBox()
        self.sp_oauth_port.setRange(1024, 65535)
        self.sp_oauth_port.setValue(8765)

        redir_row = QHBoxLayout()
        self.lbl_redir = QLineEdit("http://localhost:8765/callback")
        self.lbl_redir.setReadOnly(True)
        self.sp_oauth_port.valueChanged.connect(
            lambda p: self.lbl_redir.setText(f"http://localhost:{p}/callback")
        )
        btn_copy_redir = QPushButton("복사")
        btn_copy_redir.setObjectName("ChipBtn")
        btn_copy_redir.clicked.connect(
            lambda: QApplication.clipboard().setText(self.lbl_redir.text())
        )
        redir_row.addWidget(self.lbl_redir, 1)
        redir_row.addWidget(btn_copy_redir)

        theme = self.ctx.config.ui.theme
        form.addRow(
            "Meta App ID",
            with_link_buttons(self.ed_oauth_app_id, [("앱 콘솔", META_APPS_CONSOLE_URL)], theme=theme),
        )
        form.addRow("Meta App Secret", self.ed_oauth_secret)
        form.addRow("Redirect URI (1회 등록)", redir_row)
        form.addRow("콜백 포트", self.sp_oauth_port)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_open_apps = QPushButton("Meta 앱 설정 열기")
        btn_open_apps.setObjectName("SecondaryBtn")
        btn_open_apps.clicked.connect(lambda: self._safe_open_console())
        btn_login = QPushButton("  브라우저로 1-클릭 메타 로그인")
        btn_login.setObjectName("PrimaryBtn")
        btn_login.setIcon(svg_icon("bolt", "#ffffff", 18))
        btn_login.setIconSize(QSize(18, 18))
        btn_login.clicked.connect(self._start_oauth_login)
        row.addWidget(btn_open_apps)
        row.addStretch()
        row.addWidget(btn_login)
        lay.addLayout(row)
        return w

    def _build_explorer_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        info = QLabel(
            "버튼 하나로 앱이 Google Chrome을 직접 조작해 Meta 앱 목록 → App ID, 앱 설정 → App Secret, "
            "Graph API Explorer → 권한 추가 · 액세스 토큰 생성까지 진행하고 값을 자동으로 넣습니다.\n"
            "지금 쓰는 Chrome을 그대로(기존 로그인 유지) 조작합니다. 원격 디버깅이 꺼져 있으면 Chrome 주소창에 "
            "chrome://inspect/#remote-debugging 을 입력해 켜고(다 쓴 뒤 끌 수 있음), 연결할 때 Chrome이 묻는 '허용'을 눌러 주세요. "
            "로그인 · 비밀번호 재확인 · 권한 승인 팝업은 직접 눌러 주세요."
        )
        info.setObjectName("MutedText")
        info.setWordWrap(True)
        lay.addWidget(info)

        form = QFormLayout()
        self.cb_capture_browser = QComboBox()
        self.cb_capture_browser.addItem("내 Google Chrome 그대로 자동 조작 (권장 · 토큰 + App ID + Secret)", CAPTURE_AUTO_CHROME)
        self.cb_capture_browser.addItem("Playwright 내장 브라우저 자동 조작", CAPTURE_AUTO_BUILTIN)
        self.cb_capture_browser.addItem("사용 중인 Google Chrome (기존 로그인 · 토큰 감지만)", CAPTURE_WATCH_REAL)
        form.addRow("실행 브라우저", self.cb_capture_browser)
        self.ed_chrome_app_id = QLineEdit(self._saved_app_id)
        self.ed_chrome_app_id.setPlaceholderText("비워 두면 자동으로 찾음 · Meta 앱이 여러 개일 때만 입력")
        form.addRow("Meta App ID (선택)", self.ed_chrome_app_id)
        lay.addLayout(form)

        row = QHBoxLayout()
        btn_capture = QPushButton("  Chrome 열고 토큰 · API 자동 가져오기")
        btn_capture.setObjectName("PrimaryBtn")
        btn_capture.setIcon(svg_icon("browser", "#ffffff", 18))
        btn_capture.setIconSize(QSize(18, 18))
        btn_capture.clicked.connect(self._start_explorer_capture)
        row.addStretch()
        row.addWidget(btn_capture)
        lay.addLayout(row)
        lay.addStretch()
        return w

    def _set_status(self, text: str, kind: str = "info") -> None:
        obj = {"ok": "BadgeOk", "warn": "BadgeWarn", "err": "BadgeErr"}.get(kind, "BadgeInfo")
        self.lbl_status.setText(text)
        self.lbl_status.setObjectName(obj)
        self.lbl_status.style().unpolish(self.lbl_status)
        self.lbl_status.style().polish(self.lbl_status)

    def _paste_from_clipboard(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self.ed_blob.setPlainText(text)
            if parse_meta_credentials_blob(text).get("access_token"):
                self._start_smart_lookup()

    def _load_from_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "토큰 · API 정보 파일 선택",
            "",
            "자격증명 파일 (*.env *.json *.txt);;모든 파일 (*)",
        )
        if not path:
            return
        self.load_credentials_file(Path(path))

    def load_credentials_file(self, path: Path) -> None:
        try:
            with open(path, "rb") as fh:
                raw = fh.read(262_144)  # 실수로 큰 파일을 골라도 앱이 멈추지 않게 앞부분만 읽는다
        except OSError as exc:
            QMessageBox.warning(self, "파일 열기 실패", str(exc))
            return
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp949", errors="replace")
        self.ed_blob.setPlainText(text)
        self._start_smart_lookup()

    def _begin(self, status: str) -> bool:
        """새 작업을 시작해도 되면 상태를 정리하고 True. 두 작업이 Chrome과 결과를 서로 덮어쓰지 않게 막는다."""
        if self._worker is not None and self._worker.isRunning():
            self._set_status("이전 작업을 끝내는 중입니다 · 잠시 후 다시 눌러 주세요", "warn")
            return False
        self._stop_clipboard_watch()
        self._capture_cancel.clear()
        self._cancelled = False
        self.btn_cancel_op.setEnabled(True)
        self._set_status(status, "info")
        return True

    def _run_worker(self, worker: _OAuthWorker | _SmartLookupWorker | _ExplorerCaptureWorker) -> None:
        self._worker = worker
        worker.finished_ok.connect(self._on_accounts_found)
        worker.failed.connect(self._on_error)
        worker.start()

    def _start_instagram_connect(self) -> None:
        """사용자의 Chrome에서 토큰 발급 화면을 열고, 복사한 토큰이 클립보드에 들어오면 바로 연결한다."""
        if not self._begin("토큰 복사를 기다리는 중…"):
            return
        if not self.ctx.chrome.open_in_real_chrome(META_APPS_CONSOLE_URL):
            QMessageBox.warning(
                self, "브라우저 안내", f"브라우저를 열지 못했습니다. 이 주소를 직접 열어 주세요:\n{META_APPS_CONSOLE_URL}"
            )
        # 주기적으로 읽지 않고 클립보드가 바뀔 때만 확인한다 (버튼을 누르기 전 내용은 읽지 않음)
        QApplication.clipboard().dataChanged.connect(self._check_clipboard)
        self._watching_clipboard = True

    def _stop_clipboard_watch(self) -> None:
        if self._watching_clipboard:
            QApplication.clipboard().dataChanged.disconnect(self._check_clipboard)
            self._watching_clipboard = False

    def _check_clipboard(self) -> None:
        text = QApplication.clipboard().text()
        if len(parse_meta_credentials_blob(text).get("access_token", "")) < 40:
            return  # 토큰이 아닌 다른 글을 복사한 경우 계속 기다린다
        self._stop_clipboard_watch()
        self.ed_blob.setPlainText(text)
        self._start_smart_lookup()

    def _safe_open_console(self) -> None:
        try:
            self.ctx.meta_setup.open_apps_console()
        except Exception as exc:
            QMessageBox.warning(self, "브라우저 안내", str(exc))

    def _start_smart_lookup(self) -> None:
        parsed = parse_meta_credentials_blob(self.ed_blob.toPlainText())
        token = parsed.get("access_token", "")
        if not token:
            QMessageBox.information(
                self,
                "토큰 필요",
                "붙여넣은 내용에서 Meta/Instagram 액세스 토큰(EA... 또는 IG...)을 찾지 못했습니다.",
            )
            return
        app_id = parsed.get("app_id") or self.ed_oauth_app_id.text().strip()
        app_secret = parsed.get("app_secret") or self.ed_oauth_secret.text().strip()
        ig_user_id = parsed.get("ig_user_id") or self.ed_smart_ig_id.text().strip()
        if not self._begin("계정 조회 중…"):
            return
        self._run_worker(
            _SmartLookupWorker(
                token=token,
                app_id=app_id,
                app_secret=app_secret,
                api_version=self.ctx.config.instagram.graph_api_version,
                ig_user_id=ig_user_id,
            )
        )

    def _start_oauth_login(self) -> None:
        app_id = self.ed_oauth_app_id.text().strip()
        app_secret = self.ed_oauth_secret.text().strip()
        if not app_id or not app_secret:
            QMessageBox.information(self, "입력 필요", "Meta App ID와 App Secret을 먼저 입력해 주세요.")
            return
        if not self._begin("브라우저 로그인 대기 중…"):
            return
        self._run_worker(
            _OAuthWorker(
                flow=self._flow,
                ctx=self.ctx,
                app_id=app_id,
                app_secret=app_secret,
                port=self.sp_oauth_port.value(),
            )
        )

    def _start_explorer_capture(self) -> None:
        if not self._begin("Chrome 준비 중…"):
            return
        app_id = self.ed_chrome_app_id.text().strip() or self.ed_oauth_app_id.text().strip()
        worker = _ExplorerCaptureWorker(
            ctx=self.ctx,
            app_id=app_id,
            # 저장된 Secret은 저장된 App ID의 것이므로 다른 앱을 고르면 넘기지 않는다 (장기 토큰 변환 실패 방지)
            app_secret=self.ed_oauth_secret.text().strip() if app_id == self.ed_oauth_app_id.text().strip() else "",
            mode=str(self.cb_capture_browser.currentData()),
            cancel_event=self._capture_cancel,
        )
        worker.status_changed.connect(lambda s: self._cancelled or self._set_status(s, "info"))
        worker.creds_collected.connect(self._on_creds_collected)
        self._run_worker(worker)

    def _on_creds_collected(self, creds: dict[str, Any]) -> None:
        if creds.get("app_id"):
            self.ed_oauth_app_id.setText(str(creds["app_id"]))
            self.ed_chrome_app_id.setText(str(creds["app_id"]))
        if creds.get("app_secret"):
            self.ed_oauth_secret.setText(str(creds["app_secret"]))

    def _cancel_flow(self) -> None:
        self._cancelled = True
        self._stop_clipboard_watch()
        self._flow.cancel()
        self._capture_cancel.set()
        self.btn_cancel_op.setEnabled(False)
        self._set_status("취소됨", "warn")

    def done(self, result: int) -> None:
        self._cancel_flow()
        super().done(result)

    def _on_accounts_found(self, result: dict[str, Any]) -> None:
        if self._cancelled:
            return
        self.btn_cancel_op.setEnabled(False)
        self._last_result = result
        accounts = result.get("accounts", [])
        self.account_list.clear()
        for acc in accounts:
            uname = acc.get("username") or "(이름 없음)"
            page_name = acc.get("page_name") or ""
            ig_id = acc.get("ig_user_id") or ""
            parts = [f"@{uname}", f"페이지: {page_name}" if page_name else "", f"IG ID: {ig_id}"]
            item = QListWidgetItem("  ·  ".join(p for p in parts if p))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.account_list.addItem(item)
        self.btn_apply.setEnabled(bool(accounts))
        badge_txt = f"{len(accounts)}개 발견"
        if any(acc.get("expires_at") == TOKEN_NEVER_EXPIRES for acc in accounts):
            badge_txt += " · 만료되지 않는 토큰"
        elif result.get("exchanged"):
            badge_txt += " · 60일 토큰 변환됨"
        warning = self._short_token_warning(result)
        if warning:
            badge_txt += " · 만료일 확인 필요"
        self._set_status(badge_txt, "ok" if accounts and not warning else "warn")

    @staticmethod
    def _short_token_warning(result: dict[str, Any]) -> str:
        """Facebook 토큰을 장기 토큰으로 바꾸지 못했으면 몇 시간 뒤 끊길 수 있다고 알린다."""
        if result.get("exchanged") or not str(result.get("access_token") or "").startswith("EA"):
            return ""
        return (
            "\n\n이 토큰은 60일 토큰으로 바꾸지 못해 몇 시간 뒤 만료될 수 있습니다.\n"
            "App ID와 App Secret을 함께 넣어 다시 연결하면 오래 쓸 수 있습니다."
        )

    def _on_error(self, msg: str) -> None:
        if self._cancelled:
            return  # 직접 취소했거나 창을 닫은 뒤에는 오류 창을 띄우지 않는다
        self.btn_cancel_op.setEnabled(False)
        self._set_status("조회 실패", "err")
        QMessageBox.warning(self, "계정 연결 실패", msg)

    def apply_discovered_accounts(
        self,
        result: dict[str, Any],
        selected_indices: list[int] | None = None,
    ) -> list[AccountProfile]:
        """발견된 계정을 AppConfig 프로필과 OS Keyring에 일괄 저장한다 (테스트 가능하도록 팝업 분리)."""
        accounts = result.get("accounts", [])
        if selected_indices is None:
            selected_indices = list(range(len(accounts)))
        token = str(result.get("access_token") or "")
        app_id = str(result.get("app_id") or "")
        app_secret = str(result.get("app_secret") or "")
        expires_at = str(result.get("expires_at") or "")

        saved: list[AccountProfile] = []
        for pos, idx in enumerate(selected_indices):
            if not (0 <= idx < len(accounts)):
                continue
            acc = accounts[idx]
            uname = str(acc.get("username") or "").lstrip("@")
            ig_id = str(acc.get("ig_user_id") or "")
            acc_token = str(acc.get("access_token") or token)
            existing = next(
                (a for a in self.ctx.config.accounts if (ig_id and a.ig_user_id == ig_id) or (uname and a.username.lower() == uname.lower())),
                None,
            )
            acc_id = existing.id if existing else f"ig_{uname or uuid.uuid4().hex[:8]}"
            profile = AccountProfile(
                id=acc_id,
                label=existing.label if existing else str(acc.get("page_name") or ""),
                username=uname or acc_id,
                ig_user_id=ig_id,
                page_id=str(acc.get("page_id") or ""),
                page_name=str(acc.get("page_name") or ""),
                meta_app_id=app_id or (existing.meta_app_id if existing else ""),
                queue_folder_name=(existing.queue_folder_name if existing else ""),
                queue_folder_id=(existing.queue_folder_id if existing else ""),
                watermark_text=(existing.watermark_text if existing else f"@{uname}" if uname else ""),
                brand_tone=(existing.brand_tone if existing else ""),
                token_expires_at=str(acc.get("expires_at") or expires_at),
            )
            with self.ctx.account_lock:
                stored = self.ctx.config.upsert_account(profile, set_active=(pos == 0))
                if acc_token:
                    self.ctx.secrets.set_account_secret(stored.id, "meta_token", acc_token)
                if ig_id:
                    self.ctx.secrets.set_account_secret(stored.id, "ig_user_id", ig_id)
                if app_id:
                    self.ctx.secrets.set_account_secret(stored.id, "app_id", app_id)
                if app_secret:
                    self.ctx.secrets.set_account_secret(stored.id, "app_secret", app_secret)
            saved.append(stored)

        self.ctx.save_config()
        self.added_profiles = saved
        return saved

    def _on_apply_clicked(self) -> None:
        if not self._last_result:
            return
        selected = [
            i
            for i in range(self.account_list.count())
            if self.account_list.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not selected:
            QMessageBox.information(self, "선택 필요", "추가할 인스타그램 계정을 1개 이상 체크해 주세요.")
            return
        saved = self.apply_discovered_accounts(self._last_result, selected_indices=selected)
        names = ", ".join(f"@{p.username}" for p in saved)
        QMessageBox.information(self, "계정 연결 완료", f"연결된 계정: {names}{self._short_token_warning(self._last_result)}")
        self.accept()
