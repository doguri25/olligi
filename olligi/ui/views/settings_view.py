"""설정 뷰: 시각적 업로드 시간 설정, 요일 칩, 내장/외장 브라우저 전환, 다크/라이트 테마."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTime, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.config import AccountProfile
from olligi.browser.chrome_manager import install_builtin_browser, is_builtin_browser_installed
from olligi.core.links import (
    CLAUDE_API_KEY_URL,
    CLOUDFLARE_R2_URL,
    GAS_HOME_URL,
    GEMINI_API_KEY_URL,
    GOOGLE_CLOUD_OAUTH_URL,
    GOOGLE_DRIVE_URL,
    META_APPS_CONSOLE_URL,
    META_GRAPH_EXPLORER_URL,
    META_TOKEN_DEBUGGER_URL,
)
from olligi.core.models import BatchLimitMode, ChromeMode, ComposeMode, HostingStrategy, QueueSort
from olligi.providers.drive_client import GoogleDriveClient, find_client_secret_json, parse_client_config
from olligi.storage.secrets import (
    CLAUDE_API_KEY,
    GAS_HMAC_SECRET,
    GEMINI_API_KEY,
    GOOGLE_OAUTH_CLIENT_JSON,
    GOOGLE_OAUTH_TOKEN_JSON,
    S3_ACCESS_KEY_ID,
    S3_SECRET_ACCESS_KEY,
)
from olligi.ui.icons import make_brand_pixmap, set_themed_icon, svg_icon, theme_icon_color
from olligi.ui.widgets.flow_layout import FlowLayout
from olligi.ui.widgets.link_helpers import with_link_buttons
from olligi.ui.widgets.view_helpers import local_time, reselect_row, scrollable
from olligi.version import APP_AUTHOR_CREDIT, APP_NAME, APP_REPO, APP_VERSION

DAYS_KO = [
    ("MON", "월"),
    ("TUE", "화"),
    ("WED", "수"),
    ("THU", "목"),
    ("FRI", "금"),
    ("SAT", "토"),
    ("SUN", "일"),
]


class BrowserInstallWorker(QThread):
    progress = Signal(str)
    done = Signal(bool, str)

    def run(self) -> None:
        try:
            exe = install_builtin_browser(progress_callback=self.progress.emit)
            self.done.emit(True, f"내장 Chromium 설치 완료:\n{exe}")
        except Exception as exc:
            self.done.emit(False, str(exc))


class DriveOAuthBridge(QObject):
    """작업 스레드의 Drive OAuth 결과를 UI 스레드 슬롯으로 넘긴다."""

    done = Signal(str, str)  # client_json, token_json
    failed = Signal(str)


def _drive_oauth_error_text(exc: Exception) -> str:
    from google_auth_oauthlib.flow import WSGITimeoutError

    text = str(exc) or type(exc).__name__
    if isinstance(exc, WSGITimeoutError):
        return "5분 안에 브라우저에서 로그인 · 허용을 마치지 않아 연결을 취소했습니다. 다시 눌러 주세요."
    if "access_denied" in text:
        return "Google 화면에서 허용하지 않아 연결되지 않았습니다."
    return text


def _run_drive_oauth(bridge: DriveOAuthBridge, client_json: str) -> None:
    """시스템 브라우저로 Google 로그인 · 허용을 받아 Drive token JSON을 돌려준다 (최대 5분 대기)."""
    try:
        token_json = GoogleDriveClient().run_oauth_login(client_json)
    except Exception as exc:
        bridge.failed.emit(_drive_oauth_error_text(exc))
    else:
        bridge.done.emit(client_json, token_json)


class DriveConnectMixin:
    """설정 화면과 초기 설정 마법사가 함께 쓰는 Google Drive 연결 줄. self.ctx가 필요하다."""

    ctx: AppContext

    def _on_drive_changed(self) -> None:
        """Drive를 연결하거나 해제한 뒤 호출된다."""

    def _build_drive_row(self) -> QWidget:
        oauth_row = QWidget()
        orl = FlowLayout(oauth_row)
        self.lbl_drive_status = QLabel()
        self.btn_drive_connect = QPushButton("  Google Drive 연결")
        self.btn_drive_connect.setObjectName("PrimaryBtn")
        set_themed_icon(self.btn_drive_connect, "key", "on_primary", 17)
        self.btn_drive_connect.setToolTip(
            "다운로드 폴더에서 가장 최근의 client_secret*.json(데스크톱 앱 OAuth 클라이언트)을 자동으로 찾아 "
            "브라우저에서 Google 로그인 · 허용 후 토큰을 Keyring에 저장합니다."
        )
        self.btn_drive_connect.clicked.connect(lambda: self.connect_drive())
        self.btn_drive_pick = QPushButton("JSON 파일 선택…")
        self.btn_drive_pick.setObjectName("SecondaryBtn")
        self.btn_drive_pick.clicked.connect(self._pick_drive_client_json)
        btn_disconnect = QPushButton("연결 해제")
        btn_disconnect.setObjectName("SecondaryBtn")
        btn_disconnect.clicked.connect(self.disconnect_drive)
        orl.addWidget(self.btn_drive_connect)
        orl.addWidget(self.btn_drive_pick)
        orl.addWidget(btn_disconnect)
        orl.addWidget(self.lbl_drive_status)
        self._drive_busy = False
        self._drive_thread: threading.Thread | None = None
        self._drive_bridge = DriveOAuthBridge()
        self._drive_bridge.done.connect(self._on_drive_connected)
        self._drive_bridge.failed.connect(self._on_drive_failed)
        self._refresh_drive_status()
        return oauth_row

    def _refresh_drive_status(self, text: str = "") -> None:
        if not text:
            text = "연결됨" if self.ctx.secrets.has(GOOGLE_OAUTH_TOKEN_JSON) else "미연결"
        self.lbl_drive_status.setText(text)

    def _pick_drive_client_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Google OAuth 클라이언트 JSON 선택", str(Path.home() / "Downloads"), "JSON (*.json)"
        )
        if path:
            self.connect_drive(Path(path))

    def connect_drive(self, client_path: Path | None = None) -> bool:
        """클라이언트 JSON(선택 파일 > 다운로드 폴더 최신 파일 > Keyring)으로 Drive OAuth를 시작한다."""
        if self._drive_busy:
            return False
        path = client_path or find_client_secret_json()
        client_json = None if path else self.ctx.secrets.get(GOOGLE_OAUTH_CLIENT_JSON)
        if path is None and not client_json:
            QMessageBox.information(
                self,
                "OAuth 클라이언트 JSON 필요",
                "다운로드 폴더에서 client_secret*.json 파일을 찾지 못했습니다.\n"
                "Google Cloud 콘솔 → Google 인증 플랫폼 → 클라이언트에서 '데스크톱 앱' 클라이언트를 만들고 "
                "JSON을 다운로드한 뒤 다시 누르거나 'JSON 파일 선택…'으로 지정해 주세요.",
            )
            return False
        if path is not None:
            try:
                client_json = parse_client_config(path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeDecodeError) as exc:
                QMessageBox.warning(self, "파일 읽기 실패", str(exc))
                return False
            if not client_json:
                QMessageBox.warning(
                    self, "지원하지 않는 JSON", f"{path.name}\n'데스크톱 앱' 유형 OAuth 클라이언트 JSON이 아닙니다."
                )
                return False
        self._set_drive_busy(True)
        self._refresh_drive_status("브라우저 로그인 대기 중… (최대 5분)")
        # 로그인 대기 중 앱을 종료해도 강제 종료(QThread 파괴)되지 않도록 데몬 스레드에서 기다린다
        self._drive_thread = threading.Thread(
            target=_run_drive_oauth, args=(self._drive_bridge, client_json), daemon=True
        )
        self._drive_thread.start()
        return True

    def _set_drive_busy(self, busy: bool) -> None:
        self._drive_busy = busy
        self.btn_drive_connect.setEnabled(not busy)
        self.btn_drive_pick.setEnabled(not busy)

    def _on_drive_connected(self, client_json: str, token_json: str) -> None:
        self._set_drive_busy(False)
        self.ctx.secrets.set(GOOGLE_OAUTH_CLIENT_JSON, client_json)
        self.ctx.secrets.set(GOOGLE_OAUTH_TOKEN_JSON, token_json)
        self.ctx.reset_drive_client()
        self._refresh_drive_status()
        self._on_drive_changed()

    def _on_drive_failed(self, msg: str) -> None:
        self._set_drive_busy(False)
        self._refresh_drive_status()
        QMessageBox.warning(self, "Google Drive 연결 실패", msg)

    def disconnect_drive(self) -> None:
        self.ctx.secrets.delete(GOOGLE_OAUTH_TOKEN_JSON)
        self.ctx.reset_drive_client()
        self._refresh_drive_status()
        self._on_drive_changed()


class SettingsView(DriveConnectMixin, QWidget):
    settings_saved = Signal()
    theme_changed = Signal(str)
    update_check_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._install_worker: BrowserInstallWorker | None = None
        self._schedule_times: list[str] = list(ctx.config.schedule.times)
        self._day_buttons: dict[str, QPushButton] = {}
        self._synced_account: tuple[str, ...] = ()
        self._synced_profile: AccountProfile | None = None
        self._shown_account_id = ""  # 개별 설정 칸에 값이 표시된 계정

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("설정")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()
        self.btn_save = QPushButton("  설정 저장")
        self.btn_save.setObjectName("PrimaryBtn")
        self.btn_save.setIcon(svg_icon("check", "#ffffff", 18))
        self.btn_save.setIconSize(QSize(18, 18))
        self.btn_save.clicked.connect(self._save)
        top.addWidget(self.btn_save)
        root.addLayout(top)

        tabs = QTabWidget()
        tabs.addTab(scrollable(self._build_accounts_tab()), "계정 관리")
        tabs.addTab(scrollable(self._build_schedule_tab()), "업로드 시간 · 큐")
        tabs.addTab(scrollable(self._build_media_tab()), "게시물 · 템플릿")
        tabs.addTab(scrollable(self._build_ai_tab()), "AI · 캡션")
        tabs.addTab(scrollable(self._build_drive_tab()), "Google Drive")
        tabs.addTab(scrollable(self._build_integration_tab()), "브라우저 · Meta · 테마")
        tabs.addTab(scrollable(self._build_about_tab()), "정보")
        root.addWidget(tabs, 1)
        self.refresh_accounts()

    def _on_drive_changed(self) -> None:
        self.settings_saved.emit()

    def _build_about_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(14)

        card = QFrame()
        card.setObjectName("Card")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(22, 20, 22, 20)
        cl.setSpacing(18)
        logo = QLabel()
        logo.setFixedSize(64, 64)
        logo.setPixmap(make_brand_pixmap(64))
        info = QVBoxLayout()
        info.setSpacing(4)
        t = QLabel(f"{APP_NAME}  v{APP_VERSION}")
        t.setObjectName("PageTitle")
        author = QLabel(APP_AUTHOR_CREDIT)
        author.setStyleSheet("font-size:16px;font-weight:700;")
        author.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        repo = QLabel(f'<a href="{APP_REPO}" style="color:#6366f1">{APP_REPO}</a>')
        repo.setOpenExternalLinks(True)
        info.addWidget(t)
        info.addWidget(author)
        info.addWidget(repo)
        cl.addWidget(logo)
        cl.addLayout(info, 1)
        lay.addWidget(card)

        self.chk_auto_update = QCheckBox("앱 시작 시 자동으로 새 버전 업데이트 확인 (GitHub Releases)")
        self.chk_auto_update.setChecked(self.ctx.config.updates.auto_check_on_startup)
        lay.addWidget(self.chk_auto_update)
        self.chk_auto_install = QCheckBox("새 버전을 백그라운드로 받아 두고, 앱을 종료하면 자동으로 설치")
        self.chk_auto_install.setChecked(self.ctx.config.updates.auto_install_on_quit)
        lay.addWidget(self.chk_auto_install)

        upd_row = QHBoxLayout()
        self.lbl_last_checked = QLabel()
        self.lbl_last_checked.setObjectName("MutedText")
        btn_check = QPushButton("  지금 업데이트 확인")
        btn_check.setObjectName("PrimaryBtn")
        btn_check.setIcon(svg_icon("refresh", "#ffffff", 18))
        btn_check.setIconSize(QSize(18, 18))
        btn_check.clicked.connect(self.update_check_requested.emit)
        upd_row.addWidget(self.lbl_last_checked)
        upd_row.addStretch()
        upd_row.addWidget(btn_check)
        lay.addLayout(upd_row)

        self.refresh_update_status()
        lay.addStretch()
        return w

    def refresh_update_status(self) -> None:
        if not hasattr(self, "lbl_last_checked"):
            return
        last = self.ctx.config.updates.last_checked_at
        if last:
            self.lbl_last_checked.setText(f"마지막 확인: {local_time(last)}")
        else:
            self.lbl_last_checked.setText("아직 업데이트를 확인하지 않았습니다.")

    def _build_accounts_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        top = QHBoxLayout()
        info = QLabel("여러 인스타그램 · 메타 계정을 등록하고 활성 계정을 자유롭게 전환할 수 있습니다.")
        info.setObjectName("MutedText")
        info.setWordWrap(True)
        self.btn_add_acc = QPushButton("  간편 계정 추가")
        self.btn_add_acc.setObjectName("PrimaryBtn")
        self.btn_add_acc.setIcon(svg_icon("user_plus", "#ffffff", 18))
        self.btn_add_acc.setIconSize(QSize(18, 18))
        self.btn_add_acc.clicked.connect(self._open_account_connect)
        top.addWidget(info, 1)
        top.addWidget(self.btn_add_acc)
        lay.addLayout(top)

        list_title = QLabel("계정 목록")
        list_title.setObjectName("SectionTitle")
        lay.addWidget(list_title)
        self.acc_table = QTableWidget(0, 6)
        self.acc_table.setAlternatingRowColors(True)
        self.acc_table.verticalHeader().setDefaultSectionSize(42)
        self.acc_table.verticalHeader().setVisible(False)
        self.acc_table.setMinimumHeight(200)
        self.acc_table.setHorizontalHeaderLabels(["@계정명", "IG User ID", "연결 페이지", "전용 폴더", "토큰", "상태"])
        self.acc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for col in (0, 2):  # 긴 이름이 토큰 · 상태 열을 화면 밖으로 밀어내지 않게 한다
            self.acc_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self.acc_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.acc_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.acc_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.acc_table.itemSelectionChanged.connect(self._on_acc_select)
        lay.addWidget(self.acc_table)

        act_row = QHBoxLayout()
        btn_activate = QPushButton("선택 계정 활성화")
        btn_activate.setObjectName("SecondaryBtn")
        btn_activate.clicked.connect(self._activate_selected_account)
        btn_del = QPushButton("선택 계정 삭제")
        btn_del.setObjectName("DangerBtn")
        btn_del.clicked.connect(self._delete_selected_account)
        act_row.addWidget(btn_activate)
        act_row.addWidget(btn_del)
        act_row.addStretch()
        lay.addLayout(act_row)

        form_title = QLabel("선택 계정 개별 설정 (별칭 · 폴더 · 워터마크 · 톤)")
        form_title.setObjectName("SectionTitle")
        lay.addWidget(form_title)
        form = QFormLayout()
        self.ed_acc_label = QLineEdit()
        self.ed_acc_label.setPlaceholderText("표시 별칭 (예: 브랜드계정, 서브계정)")
        self.ed_acc_folder = QLineEdit()
        self.ed_acc_folder.setPlaceholderText("비우면 공용 대기열 폴더 사용")
        self.ed_acc_wm = QLineEdit()
        self.ed_acc_wm.setPlaceholderText("예: @myaccount")
        self.ed_acc_tone = QLineEdit()
        self.ed_acc_tone.setPlaceholderText("비우면 기본 브랜드 톤 사용")
        btn_upd = QPushButton("선택 계정 개별 설정 적용")
        btn_upd.setObjectName("SecondaryBtn")
        btn_upd.clicked.connect(self._update_selected_account_meta)
        form.addRow("별칭", self.ed_acc_label)
        form.addRow("전용 Drive 폴더명", self.ed_acc_folder)
        form.addRow("계정 워터마크", self.ed_acc_wm)
        form.addRow("계정 브랜드 톤", self.ed_acc_tone)
        form.addRow("", btn_upd)
        lay.addLayout(form)
        self._account_btns = (btn_activate, btn_del, btn_upd)
        return w

    def refresh_accounts(self) -> None:
        selected_id = self._shown_account_id
        accounts = self.ctx.config.accounts
        active_id = self.ctx.get_active_account().id
        self.acc_table.setRowCount(len(accounts))
        for r, acc in enumerate(accounts):
            creds = self.ctx.get_account_meta_credentials(acc.id)
            has_tok = "저장됨" if creds["access_token"] else "미등록"
            status = "활성 ✓" if acc.id == active_id else "대기"
            vals = [
                acc.display_label(),
                acc.ig_user_id or creds["ig_user_id"] or "-",
                acc.page_name or "-",
                acc.queue_folder_name or "(공용)",
                has_tok,
                status,
            ]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setToolTip(v)
                self.acc_table.setItem(r, c, cell)
        reselect_row(self.acc_table, next((r for r, a in enumerate(accounts) if a.id == selected_id), None))
        self._on_acc_select()
        self._sync_active_account_fields()

    def _sync_active_account_fields(self) -> None:
        """활성 계정이나 그 값이 다른 곳에서 바뀌면 입력칸을 맞춘다. 그대로면 저장 전 입력을 지우지 않는다."""
        acc = self.ctx.get_active_account()
        creds = self.ctx.get_account_meta_credentials(acc.id)
        watermark = acc.watermark_text
        current = (acc.id, acc.username, watermark, creds["ig_user_id"], creds["app_id"])
        if self._synced_profile is not None and acc is not self._synced_profile:
            # 계정을 바꾸거나 새로 연결하면 프로필 객체가 바뀐다. 예전에 붙여넣은 값이 저장되지 않게 한다
            self.ed_meta_token.clear()
            self.ed_meta_secret.clear()
        self._synced_profile = acc
        if current == self._synced_account:
            return
        self._synced_account = current
        self.ed_ig_user.setText(acc.username)
        self.ed_watermark.setText(watermark)
        self.ed_meta_ig_id.setText(creds["ig_user_id"])
        self.ed_meta_app_id.setText(creds["app_id"])

    def _selected_account_id(self) -> str | None:
        rows = self.acc_table.selectionModel().selectedRows()
        if not rows:
            return None
        idx = rows[0].row()
        if 0 <= idx < len(self.ctx.config.accounts):
            return self.ctx.config.accounts[idx].id
        return None

    def _on_acc_select(self) -> None:
        acc_id = self._selected_account_id() or ""
        for btn in self._account_btns:
            btn.setEnabled(bool(acc_id))
        if acc_id == self._shown_account_id:
            return
        self._shown_account_id = acc_id
        acc = self.ctx.config.get_account(acc_id)
        self.ed_acc_label.setText(acc.label if acc else "")
        self.ed_acc_folder.setText(acc.queue_folder_name if acc else "")
        self.ed_acc_wm.setText(acc.watermark_text if acc else "")
        self.ed_acc_tone.setText(acc.brand_tone if acc else "")

    def _activate_selected_account(self) -> None:
        acc_id = self._selected_account_id()
        if not acc_id:
            return
        self.ctx.set_active_account(acc_id)
        self.refresh_accounts()
        self.settings_saved.emit()

    def _delete_selected_account(self) -> None:
        acc_id = self._selected_account_id()
        if not acc_id:
            return
        if len(self.ctx.config.accounts) <= 1:
            QMessageBox.information(self, "삭제 불가", "최소 1개의 계정은 유지되어야 합니다.")
            return
        answer = QMessageBox.question(
            self, "계정 삭제", "이 계정과 저장된 토큰을 삭제할까요?\n다시 쓰려면 계정을 새로 연결해야 합니다."
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.ctx.delete_account(acc_id)
        self.ctx.save_config()
        self.refresh_accounts()
        self.settings_saved.emit()

    def _update_selected_account_meta(self) -> None:
        acc_id = self._selected_account_id()
        acc = self.ctx.config.get_account(acc_id) if acc_id else None
        if not acc:
            return
        acc.label = self.ed_acc_label.text().strip()
        acc.queue_folder_name = self.ed_acc_folder.text().strip()
        acc.watermark_text = self.ed_acc_wm.text().strip()
        acc.brand_tone = self.ed_acc_tone.text().strip()
        self.ctx.save_config()
        self.refresh_accounts()
        self.settings_saved.emit()

    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        cfg = self.ctx.config.schedule

        self.chk_sched_enabled = QCheckBox("매일 정기 자동 업로드 스케줄러 활성화")
        self.chk_sched_enabled.setChecked(cfg.enabled)
        lay.addWidget(self.chk_sched_enabled)

        # 시간 추가기
        add_row = QHBoxLayout()
        self.time_picker = QTimeEdit(QTime(12, 0))
        self.time_picker.setDisplayFormat("HH:mm")
        btn_add_time = QPushButton("  시간 추가")
        btn_add_time.setObjectName("PrimaryBtn")
        btn_add_time.setIcon(svg_icon("plus", "#ffffff", 18))
        btn_add_time.setIconSize(QSize(18, 18))
        btn_add_time.clicked.connect(self._add_selected_time)
        btn_del_time = QPushButton("  선택 시간 삭제")
        btn_del_time.setObjectName("DangerBtn")
        set_themed_icon(btn_del_time, "trash", "danger", 17, self.ctx.config.ui.theme)
        btn_del_time.clicked.connect(self._remove_selected_time)
        add_row.addWidget(QLabel("업로드 시각"))
        add_row.addWidget(self.time_picker)
        add_row.addWidget(btn_add_time)
        add_row.addWidget(btn_del_time)
        add_row.addStretch()
        lay.addLayout(add_row)

        # 빠른 프리셋
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("빠른 프리셋:"))
        for label, times in [
            ("기본 12/18/21시", ["12:00", "18:00", "21:00"]),
            ("아침·저녁 09/18시", ["09:00", "18:00"]),
            ("점심·저녁 12/20시", ["12:00", "20:00"]),
        ]:
            bp = QPushButton(label)
            bp.setObjectName("ChipBtn")
            bp.clicked.connect(lambda _=False, ts=times: self._apply_time_preset(ts))
            preset_row.addWidget(bp)
        preset_row.addStretch()
        lay.addLayout(preset_row)

        self.time_list = QListWidget()
        self.time_list.setFixedHeight(122)
        lay.addWidget(self.time_list)
        self._refresh_time_list()

        # 요일 토글 버튼
        day_row = QHBoxLayout()
        day_row.addWidget(QLabel("실행 요일"))
        active_set = {d.upper() for d in cfg.active_days}
        for code, ko in DAYS_KO:
            btn = QPushButton(ko)
            btn.setObjectName("DayChip")
            btn.setCheckable(True)
            btn.setChecked(code in active_set)
            self._day_buttons[code] = btn
            day_row.addWidget(btn)
        day_row.addStretch()
        lay.addLayout(day_row)

        # 나머지 큐 설정
        f = QFormLayout()
        self.cb_tz = QComboBox()
        self.cb_tz.setEditable(True)
        self.cb_tz.addItems(["Asia/Seoul", "UTC", "Asia/Tokyo", "America/New_York", "America/Los_Angeles"])
        self.cb_tz.setCurrentText(cfg.timezone)

        self.cb_batch_mode = QComboBox()
        self.cb_batch_mode.addItem("지정 개수만 업로드 (기본 1개)", BatchLimitMode.COUNT.value)
        self.cb_batch_mode.addItem("대기 폴더 전체 일괄 업로드", BatchLimitMode.ALL.value)
        self.cb_batch_mode.setCurrentIndex(0 if cfg.batch_limit_mode == BatchLimitMode.COUNT else 1)

        self.sp_batch_count = QSpinBox()
        self.sp_batch_count.setRange(1, 50)
        self.sp_batch_count.setValue(cfg.batch_limit_count)

        self.cb_sort = QComboBox()
        self.cb_sort.addItem("생성순 오래된 폴더 우선 (FIFO)", QueueSort.FIFO.value)
        self.cb_sort.addItem("이름 오름차순", QueueSort.NAME_ASC.value)
        self.cb_sort.addItem("최신순 (LIFO)", QueueSort.LIFO.value)
        self.cb_sort.setCurrentIndex(max(0, self.cb_sort.findData(cfg.queue_sort.value)))

        self.sp_prepare = QSpinBox()
        self.sp_prepare.setRange(0, 60)
        self.sp_prepare.setValue(cfg.prepare_minutes_before)

        f.addRow("타임존", self.cb_tz)
        f.addRow("1회 실행 업로드 방식", self.cb_batch_mode)
        f.addRow("1회 실행 업로드 개수", self.sp_batch_count)
        f.addRow("큐 정렬 기준", self.cb_sort)
        f.addRow("사전 준비 시각 (분 전)", self.sp_prepare)
        lay.addLayout(f)
        lay.addStretch()
        return w

    def _refresh_time_list(self) -> None:
        self._schedule_times = sorted(set(self._schedule_times))
        self.time_list.clear()
        self.time_list.setIconSize(QSize(18, 18))
        col = theme_icon_color(self.ctx.config.ui.theme, "accent")
        for t in self._schedule_times:
            self.time_list.addItem(QListWidgetItem(svg_icon("clock", col, 18), f"매일 {t}"))

    def refresh_icons(self, theme: str = "light") -> None:
        self._refresh_time_list()
        self.cb_theme.setCurrentIndex(max(0, self.cb_theme.findData(theme)))

    def add_time_slot(self, hhmm: str) -> None:
        if hhmm and hhmm not in self._schedule_times:
            self._schedule_times.append(hhmm)
            self._refresh_time_list()

    def _add_selected_time(self) -> None:
        self.add_time_slot(self.time_picker.time().toString("HH:mm"))

    def _remove_selected_time(self) -> None:
        row = self.time_list.currentRow()
        if 0 <= row < len(self._schedule_times):
            self._schedule_times.pop(row)
            self._refresh_time_list()

    def _apply_time_preset(self, times: list[str]) -> None:
        self._schedule_times = list(times)
        self._refresh_time_list()

    def _build_media_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        ig = self.ctx.config.instagram
        tpl = self.ctx.config.template
        self.chk_reels = QCheckBox("릴스(MP4/MOV 동영상) 업로드 허용")
        self.chk_reels.setChecked(ig.reels_enabled)
        self.cb_over10 = QComboBox()
        self.cb_over10.addItem("앞 10장만 사용 + 경고", "TRUNCATE_TO_10")
        self.cb_over10.addItem("건너뛰고 알림", "SKIP_AND_ALERT")
        self.cb_over10.setCurrentIndex(0 if ig.over_ten_images_policy == "TRUNCATE_TO_10" else 1)

        self.cb_compose = QComboBox()
        self.cb_compose.addItem("Mode 1: PNG 프레임 + 텍스트 (기본)", ComposeMode.MODE_1.value)
        self.cb_compose.addItem("Mode 2: 카드뉴스형 레이아웃", ComposeMode.MODE_2.value)
        self.cb_compose.addItem("Mode 3: 비율 보정 + 워터마크", ComposeMode.MODE_3.value)
        self.cb_compose.setCurrentIndex(max(0, self.cb_compose.findData(tpl.compose_mode.value)))

        self.cb_aspect = QComboBox()
        self.cb_aspect.addItems(["4:5", "1:1", "1.91:1", "AUTO"])
        self.cb_aspect.setCurrentText(tpl.aspect_ratio)
        self.chk_overlay = QCheckBox("텍스트 오버레이 합성")
        self.chk_overlay.setChecked(tpl.enable_text_overlay)
        self.ed_watermark = QLineEdit()
        self.ed_watermark.setPlaceholderText("비우면 워터마크를 넣지 않음")
        self.sp_opacity = QDoubleSpinBox()
        self.sp_opacity.setRange(0.0, 1.0)
        self.sp_opacity.setSingleStep(0.05)
        self.sp_opacity.setValue(tpl.watermark_opacity)

        f.addRow("게시물 유형", self.chk_reels)
        f.addRow("캐러셀 10장 초과 시", self.cb_over10)
        f.addRow("템플릿 합성 모드", self.cb_compose)
        f.addRow("출력 비율", self.cb_aspect)
        f.addRow("", self.chk_overlay)
        f.addRow("워터마크 (활성 계정)", self.ed_watermark)
        f.addRow("워터마크 투명도", self.sp_opacity)
        return w

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        ai = self.ctx.config.ai
        self.ed_text_order = QLineEdit(",".join(ai.text_provider_order))
        self.ed_brand_tone = QLineEdit(ai.brand_tone)
        self.ed_fixed_tags = QLineEdit(",".join(ai.fixed_hashtags))
        self.cb_txt_post = QComboBox()
        self.cb_txt_post.addItem("원문 그대로 사용 (기본)", "AS_IS")
        self.cb_txt_post.addItem("AI 해시태그 보강", "ENRICH_HASHTAGS")
        self.cb_txt_post.addItem("AI 톤앤매너 다듬기", "REWRITE_TONE")
        self.cb_txt_post.setCurrentIndex(max(0, self.cb_txt_post.findData(ai.txt_post_process)))

        self.ed_gemini_key = QLineEdit()
        self.ed_gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_gemini_key.setPlaceholderText("비어두면 기존 저장값 유지 (미등록 시 브라우저 Gemini 웹 사용)")
        self.ed_claude_key = QLineEdit()
        self.ed_claude_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_claude_key.setPlaceholderText("비어두면 기존 저장값 유지 (미등록 시 브라우저 Claude 웹 사용)")

        theme = self.ctx.config.ui.theme
        f.addRow("텍스트 AI 우선순위", self.ed_text_order)
        f.addRow(".txt 파일 처리 방식", self.cb_txt_post)
        f.addRow("브랜드 톤/지침", self.ed_brand_tone)
        f.addRow("고정 해시태그 (쉼표 구분)", self.ed_fixed_tags)
        f.addRow(
            "Gemini API 키 (Keyring)",
            with_link_buttons(self.ed_gemini_key, [("Gemini 키 발급", GEMINI_API_KEY_URL)], theme=theme),
        )
        f.addRow(
            "Claude API 키 (Keyring)",
            with_link_buttons(self.ed_claude_key, [("Claude 키 발급", CLAUDE_API_KEY_URL)], theme=theme),
        )
        return w

    def _build_drive_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        d = self.ctx.config.drive
        self.ed_queue_name = QLineEdit(d.queue_folder_name)
        self.ed_queue_id = QLineEdit(d.queue_folder_id)
        self.ed_tpl_name = QLineEdit(d.templates_folder_name)
        self.ed_tpl_id = QLineEdit(d.templates_folder_id)
        self.ed_done_suffix = QLineEdit(d.completed_suffix)
        self.ed_ignore_suffix = QLineEdit(d.ignore_suffix)
        self.chk_fail_suffix = QCheckBox("3회 실패 시 _오류 접미사 붙이기")
        self.chk_fail_suffix.setChecked(d.mark_failed_suffix)
        self.chk_backup_rendered = QCheckBox("합성 결과(_rendered/) 백업 저장")
        self.chk_backup_rendered.setChecked(d.save_rendered_backup)

        theme = self.ctx.config.ui.theme
        f.addRow(
            "대기열 폴더명",
            with_link_buttons(
                self.ed_queue_name,
                [("드라이브 열기", GOOGLE_DRIVE_URL), ("OAuth 발급", GOOGLE_CLOUD_OAUTH_URL)],
                theme=theme,
            ),
        )
        f.addRow("대기열 폴더 ID (선택)", self.ed_queue_id)
        f.addRow("공용 템플릿 폴더명", self.ed_tpl_name)
        f.addRow("공용 템플릿 폴더 ID (선택)", self.ed_tpl_id)
        f.addRow("완료 접미사", self.ed_done_suffix)
        f.addRow("보류(무시) 접미사", self.ed_ignore_suffix)
        f.addRow("", self.chk_fail_suffix)
        f.addRow("", self.chk_backup_rendered)

        f.insertRow(0, "Google Drive OAuth", self._build_drive_row())
        return w

    def _build_integration_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)

        # 브라우저 내장/외장 선택
        self.cb_chrome_mode = QComboBox()
        self.cb_chrome_mode.addItem("내장 브라우저 (Playwright Chromium · 권장)", ChromeMode.BUILTIN_CHROMIUM.value)
        self.cb_chrome_mode.addItem("내 Google Chrome 그대로 (원격 디버깅 · 연결마다 '허용' 필요)", ChromeMode.REAL_CHROME.value)
        self.cb_chrome_mode.addItem("외장 Google Chrome (전용 프로필)", ChromeMode.DEDICATED_PROFILE.value)
        self.cb_chrome_mode.addItem("외장 Google Chrome (기존 디버깅 포트)", ChromeMode.ATTACH_PORT.value)
        self.cb_chrome_mode.setCurrentIndex(
            max(0, self.cb_chrome_mode.findData(self.ctx.config.chrome.mode.value))
        )

        br_row = QHBoxLayout()
        self.lbl_builtin_status = QLabel()
        self.btn_install_builtin = QPushButton("  내장 Chromium 설치/확인")
        self.btn_install_builtin.setObjectName("SecondaryBtn")
        set_themed_icon(self.btn_install_builtin, "browser", "accent", theme=self.ctx.config.ui.theme)
        self.btn_install_builtin.clicked.connect(self._install_builtin)
        btn_open_login = QPushButton("  브라우저 열어 로그인")
        btn_open_login.setObjectName("SecondaryBtn")
        set_themed_icon(btn_open_login, "key", size=17, theme=self.ctx.config.ui.theme)
        btn_open_login.clicked.connect(self._open_browser_login)
        br_row.addWidget(self.lbl_builtin_status, 0, Qt.AlignmentFlag.AlignVCenter)
        br_row.addStretch()
        br_row.addWidget(self.btn_install_builtin)
        br_row.addWidget(btn_open_login)
        self._refresh_builtin_status()

        self.sp_chrome_port = QSpinBox()
        self.sp_chrome_port.setRange(1024, 65535)
        self.sp_chrome_port.setValue(self.ctx.config.chrome.debug_port)

        self.cb_theme = QComboBox()
        self.cb_theme.addItem("라이트 스튜디오 (기본)", "light")
        self.cb_theme.addItem("다크 스튜디오", "dark")
        self.cb_theme.setCurrentIndex(0 if self.ctx.config.ui.theme == "light" else 1)

        self.ed_ig_user = QLineEdit()
        self.ed_meta_token = QLineEdit()
        self.ed_meta_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_meta_token.setPlaceholderText("Long-Lived Access Token (Keyring 저장)")
        self.ed_meta_ig_id = QLineEdit()
        self.ed_meta_app_id = QLineEdit()
        self.ed_meta_secret = QLineEdit()
        self.ed_meta_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_meta_secret.setPlaceholderText("Meta App Secret (토큰 갱신용, Keyring 저장)")

        self.ed_gas_url = QLineEdit(self.ctx.config.gas.web_app_url)
        self.ed_gas_secret = QLineEdit()
        self.ed_gas_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_gas_secret.setPlaceholderText("GAS HMAC 시크릿 (Keyring 저장)")

        self.cb_host = QComboBox()
        self.cb_host.addItem("Google Drive 임시 공개 (기본)", HostingStrategy.DRIVE_TEMP_PUBLIC.value)
        self.cb_host.addItem("S3/R2/GCS 호환 버킷 (고신뢰)", HostingStrategy.S3_COMPATIBLE.value)
        self.cb_host.setCurrentIndex(
            0 if self.ctx.config.media_hosting.strategy == HostingStrategy.DRIVE_TEMP_PUBLIC else 1
        )
        self.ed_s3_endpoint = QLineEdit(self.ctx.config.media_hosting.s3_endpoint_url)
        self.ed_s3_bucket = QLineEdit(self.ctx.config.media_hosting.s3_bucket)
        self.ed_s3_public = QLineEdit(self.ctx.config.media_hosting.s3_public_base_url)
        self.ed_s3_ak = QLineEdit()
        self.ed_s3_ak.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_s3_sk = QLineEdit()
        self.ed_s3_sk.setEchoMode(QLineEdit.EchoMode.Password)

        f.addRow("UI 테마", self.cb_theme)
        f.addRow("브라우저 엔진 (내장/외장)", self.cb_chrome_mode)
        f.addRow("내장 Chromium 상태", br_row)
        f.addRow("CDP 디버깅 포트", self.sp_chrome_port)
        theme = self.ctx.config.ui.theme
        f.addRow("인스타그램 계정명", self.ed_ig_user)
        f.addRow("Instagram User ID", self.ed_meta_ig_id)
        f.addRow(
            "Meta Long-Lived Token",
            with_link_buttons(
                self.ed_meta_token,
                [("토큰 발급", META_GRAPH_EXPLORER_URL), ("토큰 검사", META_TOKEN_DEBUGGER_URL)],
                theme=theme,
            ),
        )
        f.addRow(
            "Meta App ID",
            with_link_buttons(self.ed_meta_app_id, [("Meta 앱 콘솔", META_APPS_CONSOLE_URL)], theme=theme),
        )
        f.addRow(
            "Meta App Secret",
            with_link_buttons(self.ed_meta_secret, [("앱 설정", META_APPS_CONSOLE_URL)], theme=theme),
        )
        easy_row = QWidget()
        er = QHBoxLayout(easy_row)
        er.setContentsMargins(0, 0, 0, 0)
        btn_clip_fill = QPushButton("  클립보드로 한 번에 채우기")
        btn_clip_fill.setObjectName("SecondaryBtn")
        set_themed_icon(btn_clip_fill, "clipboard", "accent", 17, theme)
        btn_clip_fill.setToolTip("토큰 · .env · JSON 텍스트를 복사한 뒤 누르면 토큰 / App ID / App Secret / IG ID 칸을 자동으로 채웁니다.")
        btn_clip_fill.clicked.connect(self._fill_meta_from_clipboard)
        btn_chrome_auto = QPushButton("  Chrome 자동 가져오기")
        btn_chrome_auto.setObjectName("PrimaryBtn")
        btn_chrome_auto.setIcon(svg_icon("browser", "#ffffff", 17))
        btn_chrome_auto.setIconSize(QSize(17, 17))
        btn_chrome_auto.setToolTip("Chrome을 직접 조작해 Meta App ID · App Secret · 액세스 토큰을 가져와 계정을 연결합니다.")
        btn_chrome_auto.clicked.connect(self._open_account_connect)
        er.addWidget(btn_clip_fill)
        er.addWidget(btn_chrome_auto)
        er.addStretch()
        f.addRow("토큰 · API 간편 입력", easy_row)
        f.addRow(
            "GAS Web App URL",
            with_link_buttons(self.ed_gas_url, [("GAS 열기", GAS_HOME_URL)], theme=theme),
        )
        f.addRow("GAS HMAC Secret", self.ed_gas_secret)
        f.addRow("임시 미디어 호스팅", self.cb_host)
        f.addRow("S3 Endpoint / Bucket / Base", self._triple_row(self.ed_s3_endpoint, self.ed_s3_bucket, self.ed_s3_public))
        f.addRow(
            "S3 Access / Secret Key",
            with_link_buttons(
                self._double_row(self.ed_s3_ak, self.ed_s3_sk),
                [("R2 콘솔", CLOUDFLARE_R2_URL)],
                theme=theme,
            ),
        )
        return w

    def _fill_meta_from_clipboard(self) -> None:
        from olligi.providers.meta_oauth import parse_meta_credentials_blob

        parsed = parse_meta_credentials_blob(QApplication.clipboard().text())
        targets = (
            ("access_token", self.ed_meta_token, "토큰"),
            ("app_id", self.ed_meta_app_id, "App ID"),
            ("app_secret", self.ed_meta_secret, "App Secret"),
            ("ig_user_id", self.ed_meta_ig_id, "IG User ID"),
        )
        filled: list[str] = []
        for key, field, label in targets:
            if parsed.get(key):
                field.setText(parsed[key])
                filled.append(label)
        if not filled:
            QMessageBox.information(
                self,
                "클립보드 확인",
                "클립보드에서 토큰(EA... / IG...)이나 APP_ID · APP_SECRET 값을 찾지 못했습니다.\n"
                "토큰 또는 .env / JSON 텍스트를 복사한 뒤 다시 눌러 주세요.",
            )
            return
        QMessageBox.information(
            self,
            "자동 채우기 완료",
            f"채운 항목: {', '.join(filled)}\n'설정 저장'을 누르면 OS Keyring에 안전하게 저장됩니다.",
        )

    def reload_wizard_fields(self) -> None:
        """초기 설정 마법사가 바꾼 값을 입력칸에 반영한다. 그대로 두면 설정 저장이 옛 값으로 되돌린다."""
        self.ed_gas_url.setText(self.ctx.config.gas.web_app_url)
        self.cb_chrome_mode.setCurrentIndex(max(0, self.cb_chrome_mode.findData(self.ctx.config.chrome.mode.value)))
        if not self._drive_busy:
            self._refresh_drive_status()

    def _open_account_connect(self) -> None:
        from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

        if AccountConnectDialog(self.ctx, parent=self).exec():
            self.refresh_accounts()
            self.settings_saved.emit()

    @staticmethod
    def _double_row(a: QWidget, b: QWidget) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(a)
        lay.addWidget(b)
        return box

    @staticmethod
    def _triple_row(a: QWidget, b: QWidget, c: QWidget) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(a)
        lay.addWidget(b)
        lay.addWidget(c)
        return box

    def _refresh_builtin_status(self) -> None:
        if is_builtin_browser_installed():
            self.lbl_builtin_status.setText("설치됨 ✓")
            self.lbl_builtin_status.setObjectName("BadgeOk")
        else:
            self.lbl_builtin_status.setText("미설치")
            self.lbl_builtin_status.setObjectName("BadgeWarn")
        self.lbl_builtin_status.style().unpolish(self.lbl_builtin_status)
        self.lbl_builtin_status.style().polish(self.lbl_builtin_status)

    def _install_builtin(self) -> None:
        if self._install_worker and self._install_worker.isRunning():
            return
        self.btn_install_builtin.setEnabled(False)
        self.lbl_builtin_status.setText("설치 중…")
        self._install_worker = BrowserInstallWorker()
        self._install_worker.progress.connect(lambda msg: self.lbl_builtin_status.setText(msg[:38]))
        self._install_worker.done.connect(self._on_install_done)
        self._install_worker.start()

    def _on_install_done(self, ok: bool, msg: str) -> None:
        self.btn_install_builtin.setEnabled(True)
        self._refresh_builtin_status()
        if ok:
            QMessageBox.information(self, "설치 완료", msg)
        else:
            QMessageBox.warning(self, "설치 실패", msg)

    def _open_browser_login(self) -> None:
        self.ctx.config.chrome.mode = ChromeMode(self.cb_chrome_mode.currentData())
        self.ctx.config.chrome.debug_port = self.sp_chrome_port.value()
        self.ctx.chrome.config = self.ctx.config.chrome
        try:
            self.ctx.chrome.open_url("https://gemini.google.com/app")
        except Exception as exc:
            QMessageBox.warning(self, "브라우저 실행 안내", str(exc))

    def apply_to_config(self) -> str:
        """현재 UI 입력값을 AppConfig 및 Keyring에 반영하고 저장한다 (테스트 가능하도록 팝업 분리)."""
        cfg = self.ctx.config
        cfg.schedule.enabled = self.chk_sched_enabled.isChecked()
        cfg.schedule.times = list(self._schedule_times)
        cfg.schedule.active_days = [code for code, btn in self._day_buttons.items() if btn.isChecked()]
        cfg.schedule.timezone = self.cb_tz.currentText().strip() or "Asia/Seoul"
        cfg.schedule.batch_limit_mode = BatchLimitMode(self.cb_batch_mode.currentData())
        cfg.schedule.batch_limit_count = self.sp_batch_count.value()
        cfg.schedule.queue_sort = QueueSort(self.cb_sort.currentData())
        cfg.schedule.prepare_minutes_before = self.sp_prepare.value()

        acc = self.ctx.get_active_account()
        old_name = acc.username
        acc.username = self.ed_ig_user.text().strip().lstrip("@") or old_name
        cfg.instagram.target_username = acc.username
        cfg.instagram.reels_enabled = self.chk_reels.isChecked()
        cfg.instagram.over_ten_images_policy = self.cb_over10.currentData()

        cfg.template.compose_mode = ComposeMode(self.cb_compose.currentData())
        cfg.template.aspect_ratio = self.cb_aspect.currentText()  # type: ignore[assignment]
        cfg.template.enable_text_overlay = self.chk_overlay.isChecked()
        watermark = self.ed_watermark.text().strip()
        # 계정명을 그대로 쓰던 워터마크는 바뀐 계정명을 따라간다
        acc.watermark_text = f"@{acc.username}" if watermark == f"@{old_name}" else watermark
        if self._shown_account_id == acc.id:
            self.ed_acc_wm.setText(acc.watermark_text)
        cfg.template.watermark_opacity = float(self.sp_opacity.value())

        cfg.ai.text_provider_order = [p.strip() for p in self.ed_text_order.text().split(",") if p.strip()]
        cfg.ai.txt_post_process = self.cb_txt_post.currentData()
        cfg.ai.brand_tone = self.ed_brand_tone.text().strip()
        cfg.ai.fixed_hashtags = [t.strip() for t in self.ed_fixed_tags.text().split(",") if t.strip()]

        cfg.drive.queue_folder_name = self.ed_queue_name.text().strip() or "올리기도우미_대기열"
        cfg.drive.queue_folder_id = self.ed_queue_id.text().strip()
        cfg.drive.templates_folder_name = self.ed_tpl_name.text().strip() or "올리기도우미_템플릿"
        cfg.drive.templates_folder_id = self.ed_tpl_id.text().strip()
        cfg.drive.completed_suffix = self.ed_done_suffix.text().strip() or "_완료"
        cfg.drive.ignore_suffix = self.ed_ignore_suffix.text().strip() or "_보류"
        cfg.drive.mark_failed_suffix = self.chk_fail_suffix.isChecked()
        cfg.drive.save_rendered_backup = self.chk_backup_rendered.isChecked()

        cfg.gas.web_app_url = self.ed_gas_url.text().strip()
        cfg.chrome.mode = ChromeMode(self.cb_chrome_mode.currentData())
        cfg.chrome.debug_port = self.sp_chrome_port.value()
        new_theme = str(self.cb_theme.currentData())
        cfg.ui.theme = new_theme  # type: ignore[assignment]
        if hasattr(self, "chk_auto_update"):
            cfg.updates.auto_check_on_startup = self.chk_auto_update.isChecked()
            cfg.updates.auto_install_on_quit = self.chk_auto_install.isChecked()
            if not cfg.updates.auto_install_on_quit and cfg.updates.pending_installer_path:
                # 자동 설치를 끄면 받아 둔 설치 예약도 취소
                try:
                    Path(cfg.updates.pending_installer_path).unlink(missing_ok=True)
                except OSError:
                    pass  # 실행 중인 설치 파일은 지울 수 없음 (예약만 취소)
                cfg.updates.pending_installer_path = ""
                cfg.updates.pending_version = ""

        cfg.media_hosting.strategy = HostingStrategy(self.cb_host.currentData())
        cfg.media_hosting.s3_endpoint_url = self.ed_s3_endpoint.text().strip()
        cfg.media_hosting.s3_bucket = self.ed_s3_bucket.text().strip()
        cfg.media_hosting.s3_public_base_url = self.ed_s3_public.text().strip()

        if self.ed_gemini_key.text().strip():
            self.ctx.secrets.set(GEMINI_API_KEY, self.ed_gemini_key.text().strip())
            self.ed_gemini_key.clear()
        if self.ed_claude_key.text().strip():
            self.ctx.secrets.set(CLAUDE_API_KEY, self.ed_claude_key.text().strip())
            self.ed_claude_key.clear()
        self.ctx.save_meta_credentials(
            token=self.ed_meta_token.text(),
            ig_user_id=self.ed_meta_ig_id.text(),
            app_id=self.ed_meta_app_id.text(),
            app_secret=self.ed_meta_secret.text(),
        )
        self.ed_meta_token.clear()
        self.ed_meta_secret.clear()
        if self.ed_gas_secret.text().strip():
            self.ctx.secrets.set(GAS_HMAC_SECRET, self.ed_gas_secret.text().strip())
            self.ed_gas_secret.clear()
        if self.ed_s3_ak.text().strip():
            self.ctx.secrets.set(S3_ACCESS_KEY_ID, self.ed_s3_ak.text().strip())
            self.ed_s3_ak.clear()
        if self.ed_s3_sk.text().strip():
            self.ctx.secrets.set(S3_SECRET_ACCESS_KEY, self.ed_s3_sk.text().strip())
            self.ed_s3_sk.clear()

        self.ctx.save_config()
        self.theme_changed.emit(new_theme)
        self.settings_saved.emit()
        return new_theme

    def _save(self) -> None:
        self.apply_to_config()
        QMessageBox.information(self, "저장 완료", "설정이 저장되고 스케줄러·브라우저·테마에 즉시 반영되었습니다.")
