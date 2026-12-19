"""초기 설정 4단계 마법사 (Chrome 연결 → Meta 토큰 → Drive/GAS → AI 키)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from olligi.app_context import AppContext
from olligi.storage.secrets import (
    CLAUDE_API_KEY,
    GEMINI_API_KEY,
    META_IG_USER_ID,
    META_LONG_LIVED_TOKEN,
)


class SetupWizard(QWizard):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("올리기도우미 초기 설정 마법사")
        self.resize(620, 440)
        self.addPage(self._chrome_page())
        self.addPage(self._meta_page())
        self.addPage(self._drive_gas_page())
        self.addPage(self._ai_page())

    def _chrome_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle("1단계: Google Chrome 연결 및 로그인")
        lay = QVBoxLayout(page)
        info = QLabel(
            "올리기도우미는 전용 Chrome 프로필로 Google / Meta / Gemini / Claude 세션을 안전하게 유지합니다.\n"
            "아래 버튼을 눌러 열린 Chrome 창에서 각 서비스에 1회 로그인해 주세요.\n"
            "(CAPTCHA나 2단계 인증이 표시되면 직접 완료해 주세요.)"
        )
        info.setWordWrap(True)
        btn_open = QPushButton("전용 Chrome 창 열어 로그인하기")
        btn_open.clicked.connect(lambda: self._safe_open("https://gemini.google.com/app"))
        btn_launcher = QPushButton("디버깅 런처 스크립트 생성 (고급 모드)")
        btn_launcher.clicked.connect(self._create_launcher)
        lay.addWidget(info)
        lay.addWidget(btn_open)
        lay.addWidget(btn_launcher)
        lay.addStretch()
        return page

    def _meta_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle("2단계: Meta Developers & @eueuruaa 토큰 설정")
        lay = QVBoxLayout(page)
        row = QHBoxLayout()
        btn_apps = QPushButton("Meta 앱 콘솔 열기")
        btn_apps.clicked.connect(lambda: self._safe_open("https://developers.facebook.com/apps/"))
        btn_exp = QPushButton("Graph API Explorer 열기")
        btn_exp.clicked.connect(lambda: self._safe_open("https://developers.facebook.com/tools/explorer/"))
        row.addWidget(btn_apps)
        row.addWidget(btn_exp)
        lay.addLayout(row)

        form = QFormLayout()
        self.ed_ig_id = QLineEdit(self.ctx.secrets.get(META_IG_USER_ID) or "")
        self.ed_token = QLineEdit()
        self.ed_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_token.setPlaceholderText("발급한 Long-Lived Access Token 붙여넣기")
        form.addRow("Instagram User ID", self.ed_ig_id)
        form.addRow("Access Token", self.ed_token)
        lay.addLayout(form)
        return page

    def _drive_gas_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle("3단계: Google Drive & Apps Script 배포")
        lay = QVBoxLayout(page)
        btn_gas = QPushButton("script.google.com 열기")
        btn_gas.clicked.connect(lambda: self._safe_open("https://script.google.com/home"))
        self.ed_gas_url = QLineEdit(self.ctx.config.gas.web_app_url)
        self.ed_gas_url.setPlaceholderText("배포된 GAS Web App URL (https://script.google.com/macros/s/.../exec)")
        lay.addWidget(QLabel("PC가 꺼져 있을 때도 누락 없이 업로드하려면 gas/ 스크립트를 배포하세요."))
        lay.addWidget(btn_gas)
        lay.addWidget(self.ed_gas_url)
        lay.addStretch()
        return page

    def _ai_page(self) -> QWizardPage:
        page = QWizardPage()
        page.setTitle("4단계: AI API 키 등록 (선택)")
        lay = QVBoxLayout(page)
        lay.addWidget(QLabel("API 키를 비워두면 로그인된 Chrome의 Gemini / Claude 웹으로 자동 전환됩니다."))
        form = QFormLayout()
        self.ed_gemini = QLineEdit()
        self.ed_gemini.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_claude = QLineEdit()
        self.ed_claude.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Gemini API 키", self.ed_gemini)
        form.addRow("Claude API 키", self.ed_claude)
        lay.addLayout(form)
        return page

    def _safe_open(self, url: str) -> None:
        try:
            self.ctx.chrome.open_url(url)
        except Exception as exc:
            QMessageBox.warning(self, "Chrome 연결 안내", str(exc))

    def _create_launcher(self) -> None:
        path = self.ctx.chrome.create_debug_launcher_script()
        QMessageBox.information(self, "런처 생성 완료", f"생성 경로:\n{path}")

    def accept(self) -> None:
        if self.ed_ig_id.text().strip():
            self.ctx.secrets.set(META_IG_USER_ID, self.ed_ig_id.text().strip())
        if self.ed_token.text().strip():
            self.ctx.secrets.set(META_LONG_LIVED_TOKEN, self.ed_token.text().strip())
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
