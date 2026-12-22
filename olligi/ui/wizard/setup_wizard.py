"""초기 설정 4단계 마법사 (내장/외장 브라우저 선택 → Meta 토큰 → Drive/GAS → AI 키)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from olligi.app_context import AppContext
from olligi.browser.chrome_manager import is_builtin_browser_installed
from olligi.core.links import (
    CLAUDE_API_KEY_URL,
    GEMINI_API_KEY_URL,
    GOOGLE_CLOUD_OAUTH_URL,
    GOOGLE_DRIVE_URL,
    META_APPS_CONSOLE_URL,
    META_GRAPH_EXPLORER_URL,
    META_TOKEN_DEBUGGER_URL,
)
from olligi.core.models import ChromeMode
from olligi.storage.secrets import CLAUDE_API_KEY, GEMINI_API_KEY
from olligi.ui.icons import set_themed_icon
from olligi.ui.views.settings_view import BrowserInstallWorker, DriveConnectMixin
from olligi.ui.widgets.flow_layout import FlowLayout
from olligi.ui.widgets.link_helpers import make_link_button, with_link_buttons
from olligi.ui.widgets.view_helpers import center_form_labels


def _page(title: str) -> tuple[QWizardPage, QVBoxLayout]:
    """QWizard 기본 제목 줄은 테마와 상관없이 흰 바탕이라, 제목을 페이지 안에 직접 넣는다."""
    page = QWizardPage()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(24, 20, 24, 12)
    lay.setSpacing(14)
    lbl = QLabel(title)
    lbl.setObjectName("PageTitle")
    lbl.setWordWrap(True)
    lay.addWidget(lbl)
    return page, lay


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("MutedText")
    lbl.setWordWrap(True)
    return lbl


class SetupWizard(DriveConnectMixin, QWizard):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("올리기도우미 초기 설정 마법사")
        self.resize(760, 540)
        for which, text in (
            (QWizard.WizardButton.BackButton, "이전"),
            (QWizard.WizardButton.NextButton, "다음"),
            (QWizard.WizardButton.FinishButton, "완료"),
            (QWizard.WizardButton.CancelButton, "취소"),
        ):
            self.setButtonText(which, text)
        self._install_worker: BrowserInstallWorker | None = None
        self.addPage(self._browser_page())
        self.addPage(self._meta_page())
        self.addPage(self._drive_gas_page())
        self.addPage(self._ai_page())
        center_form_labels(self)

    def _browser_page(self) -> QWizardPage:
        page, lay = _page("1단계 · 브라우저 선택")
        info = _hint(
            "Playwright 내장 브라우저(Chromium) 또는 이미 설치된 외장 Google Chrome 중 선택하세요.\n"
            "로그인한 세션 쿠키는 전용 프로필에 안전하게 유지됩니다. (CAPTCHA/2FA는 직접 완료)"
        )
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("내장 브라우저 (Playwright Chromium · 권장)", ChromeMode.BUILTIN_CHROMIUM.value)
        self.cb_mode.addItem("내 Google Chrome 그대로 (원격 디버깅 · 연결마다 '허용' 필요)", ChromeMode.REAL_CHROME.value)
        self.cb_mode.addItem("외장 Google Chrome (전용 프로필)", ChromeMode.DEDICATED_PROFILE.value)
        self.cb_mode.addItem("외장 Google Chrome (디버깅 포트 연결)", ChromeMode.ATTACH_PORT.value)
        self.cb_mode.setCurrentIndex(max(0, self.cb_mode.findData(self.ctx.config.chrome.mode.value)))

        row = FlowLayout()
        self.btn_install = QPushButton("내장 Chromium 설치/확인")
        self.btn_install.setObjectName("SecondaryBtn")
        self.btn_install.clicked.connect(self._install_builtin)
        btn_open = QPushButton("선택한 브라우저 열어 로그인")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.clicked.connect(self._open_engine_login)
        btn_launcher = QPushButton("외장 디버깅 런처 생성")
        btn_launcher.setObjectName("SecondaryBtn")
        btn_launcher.clicked.connect(self._create_launcher)
        row.addWidget(self.btn_install)
        row.addWidget(btn_open)
        row.addWidget(btn_launcher)

        lay.addWidget(info)
        lay.addWidget(self.cb_mode)
        lay.addLayout(row)
        lay.addStretch()
        return page

    def _meta_page(self) -> QWizardPage:
        from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

        page, lay = _page("2단계 · 인스타그램 계정 연결")
        lay.addWidget(_hint("아래 버튼 하나로 연결할 수 있습니다. 토큰이 이미 있을 때만 밑의 칸에 직접 붙여넣으세요."))

        btn_easy = QPushButton("  간편 계정 연결 열기")
        btn_easy.setObjectName("PrimaryBtn")
        set_themed_icon(btn_easy, "bolt", "on_primary")
        self.lbl_connected = _hint("")
        self.lbl_connected.hide()

        def _open_easy() -> None:
            dlg = AccountConnectDialog(self.ctx, parent=self)
            if dlg.exec() and dlg.added_profiles:
                self.ed_token.clear()  # 먼저 붙여넣은 토큰이 방금 연결한 계정에 저장되지 않게 한다
                self.ed_ig_id.setText(dlg.added_profiles[0].ig_user_id)
                self.lbl_connected.setText("연결됨: " + ", ".join(f"@{p.username}" for p in dlg.added_profiles))
                self.lbl_connected.show()

        btn_easy.clicked.connect(_open_easy)
        lay.addWidget(btn_easy)
        lay.addWidget(self.lbl_connected)

        row = FlowLayout()
        btn_apps = QPushButton("Meta 앱 콘솔 열기")
        btn_apps.setObjectName("SecondaryBtn")
        btn_apps.clicked.connect(lambda: self._safe_open(META_APPS_CONSOLE_URL))
        btn_exp = QPushButton("Graph API Explorer 열기")
        btn_exp.setObjectName("SecondaryBtn")
        btn_exp.clicked.connect(lambda: self._safe_open(META_GRAPH_EXPLORER_URL))
        row.addWidget(btn_apps)
        row.addWidget(btn_exp)
        lay.addLayout(row)

        theme = self.ctx.config.ui.theme
        form = QFormLayout()
        self.ed_ig_id = QLineEdit(self.ctx.get_account_meta_credentials()["ig_user_id"])
        self.ed_token = QLineEdit()
        self.ed_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_token.setPlaceholderText("발급한 Long-Lived Access Token 붙여넣기")
        form.addRow("Instagram User ID", self.ed_ig_id)
        form.addRow(
            "Access Token",
            with_link_buttons(
                self.ed_token,
                [("토큰 발급", META_GRAPH_EXPLORER_URL), ("토큰 검사", META_TOKEN_DEBUGGER_URL)],
                theme=theme,
            ),
        )
        lay.addLayout(form)
        lay.addStretch()
        return page

    def _drive_gas_page(self) -> QWizardPage:
        page, lay = _page("3단계 · Google Drive 연결 (선택)")
        theme = self.ctx.config.ui.theme
        lay.addWidget(
            _hint("Drive 폴더에 사진을 넣어 두고 올리려면 연결하세요. 앱에서 직접 작성해 올릴 때는 없어도 됩니다.")
        )
        lay.addWidget(self._build_drive_row())
        link_row = FlowLayout()
        btn_gas = QPushButton("script.google.com 열기")
        btn_gas.setObjectName("SecondaryBtn")
        btn_gas.clicked.connect(lambda: self._safe_open("https://script.google.com/home"))
        link_row.addWidget(btn_gas)
        link_row.addWidget(make_link_button("Google Drive 열기", GOOGLE_DRIVE_URL, theme=theme))
        link_row.addWidget(make_link_button("Drive OAuth 발급", GOOGLE_CLOUD_OAUTH_URL, theme=theme))
        self.ed_gas_url = QLineEdit(self.ctx.config.gas.web_app_url)
        self.ed_gas_url.setPlaceholderText("배포된 GAS Web App URL (https://script.google.com/macros/s/.../exec)")
        lay.addLayout(link_row)
        lay.addWidget(_hint("PC가 꺼져 있을 때도 올리려면 gas/ 스크립트를 배포하고 그 주소를 아래에 넣으세요."))
        lay.addWidget(self.ed_gas_url)
        lay.addStretch()
        return page

    def _ai_page(self) -> QWizardPage:
        page, lay = _page("4단계 · AI API 키 등록 (선택)")
        theme = self.ctx.config.ui.theme
        lay.addWidget(_hint("API 키를 비워두면 선택한 브라우저의 Gemini / Claude 웹으로 자동 전환됩니다."))
        form = QFormLayout()
        self.ed_gemini = QLineEdit()
        self.ed_gemini.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_claude = QLineEdit()
        self.ed_claude.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(
            "Gemini API 키",
            with_link_buttons(self.ed_gemini, [("Gemini 키 발급", GEMINI_API_KEY_URL)], theme=theme),
        )
        form.addRow(
            "Claude API 키",
            with_link_buttons(self.ed_claude, [("Claude 키 발급", CLAUDE_API_KEY_URL)], theme=theme),
        )
        lay.addLayout(form)
        lay.addStretch()
        return page

    def _install_builtin(self) -> None:
        if is_builtin_browser_installed():
            QMessageBox.information(self, "확인 완료", "Playwright 내장 Chromium이 이미 설치되어 있습니다.")
            return
        self.btn_install.setEnabled(False)
        self.btn_install.setText("설치 중… (몇 분 걸릴 수 있음)")
        self._install_worker = BrowserInstallWorker()
        self._install_worker.done.connect(self._on_install_done)
        self._install_worker.start()

    def _on_install_done(self, ok: bool, msg: str) -> None:
        self.btn_install.setEnabled(True)
        self.btn_install.setText("내장 Chromium 설치/확인")
        if ok:
            QMessageBox.information(self, "설치 완료", msg)
        else:
            QMessageBox.warning(self, "설치 실패", msg)

    def _open_engine_login(self) -> None:
        """고른 엔진(내장 · 전용 프로필 · 내 Chrome)에 Gemini 로그인을 해 둔다 — 웹 AI 캡션이 그 브라우저를 쓴다."""
        self.ctx.config.chrome.mode = ChromeMode(self.cb_mode.currentData())
        self.ctx.chrome.config = self.ctx.config.chrome
        try:
            self.ctx.chrome.open_url("https://gemini.google.com/app")
        except Exception as exc:
            QMessageBox.warning(self, "브라우저 연결 안내", str(exc))

    def _safe_open(self, url: str) -> None:
        # 안내 페이지는 사용자가 쓰는 Chrome(기존 로그인)에 연다
        if not self.ctx.chrome.open_in_real_chrome(url):
            QMessageBox.warning(self, "브라우저 연결 안내", f"Chrome을 열지 못했습니다. 이 주소를 직접 열어 주세요:\n{url}")

    def _create_launcher(self) -> None:
        path = self.ctx.chrome.create_debug_launcher_script()
        QMessageBox.information(self, "런처 생성 완료", f"생성 경로:\n{path}")

    def accept(self) -> None:
        self.ctx.config.chrome.mode = ChromeMode(self.cb_mode.currentData())
        self.ctx.save_meta_credentials(token=self.ed_token.text(), ig_user_id=self.ed_ig_id.text())
        if self.ed_gas_url.text().strip():
            self.ctx.config.gas.web_app_url = self.ed_gas_url.text().strip()
        if self.ed_gemini.text().strip():
            self.ctx.secrets.set(GEMINI_API_KEY, self.ed_gemini.text().strip())
        if self.ed_claude.text().strip():
            self.ctx.secrets.set(CLAUDE_API_KEY, self.ed_claude.text().strip())
        self.ctx.config.ui.onboarding_completed = True
        self.ctx.save_config()
        super().accept()


def open_setup_wizard(ctx: AppContext, parent=None) -> bool:
    dlg = SetupWizard(ctx, parent=parent)
    return dlg.exec() == QDialog.DialogCode.Accepted
