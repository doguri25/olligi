"""대시보드 뷰: 다음 예약 시각, 요약 지표, 연결 상태, 빠른 실행."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.storage.secrets import (
    CLAUDE_API_KEY,
    GEMINI_API_KEY,
    GOOGLE_OAUTH_TOKEN_JSON,
    META_LONG_LIVED_TOKEN,
)


def _make_card(title: str, value: str = "-") -> tuple[QFrame, QLabel]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lbl_t = QLabel(title)
    lbl_t.setObjectName("CardTitle")
    lbl_v = QLabel(value)
    lbl_v.setObjectName("CardValue")
    lay.addWidget(lbl_t)
    lay.addWidget(lbl_v)
    return card, lbl_v


class DashboardView(QWidget):
    run_now_clicked = Signal()
    dry_run_clicked = Signal()
    open_wizard_clicked = Signal()
    refresh_token_clicked = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        h = QLabel("대시보드")
        h.setStyleSheet("font-size:22px;font-weight:700;")
        sub = QLabel(f"대상 계정: @{ctx.config.instagram.target_username} · 예약: {', '.join(ctx.config.schedule.times)} ({ctx.config.schedule.timezone})")
        sub.setStyleSheet("color:#64748b;")
        self.sub_label = sub
        title_box.addWidget(h)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()

        btn_wizard = QPushButton("초기 설정 마법사")
        btn_wizard.setObjectName("SecondaryBtn")
        btn_wizard.clicked.connect(self.open_wizard_clicked.emit)
        btn_dry = QPushButton("드라이런 테스트")
        btn_dry.setObjectName("SecondaryBtn")
        btn_dry.clicked.connect(self.dry_run_clicked.emit)
        btn_run = QPushButton("지금 1건 업로드")
        btn_run.setObjectName("PrimaryBtn")
        btn_run.clicked.connect(self.run_now_clicked.emit)
        header.addWidget(btn_wizard)
        header.addWidget(btn_dry)
        header.addWidget(btn_run)
        root.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(12)
        c_next, self.lbl_next = _make_card("다음 예약 실행", "-")
        c_pend, self.lbl_pending = _make_card("대기 폴더", "0")
        c_done, self.lbl_done = _make_card("게시 완료 (_완료)", "0")
        c_fail, self.lbl_failed = _make_card("실패 / 확인 필요", "0")
        grid.addWidget(c_next, 0, 0)
        grid.addWidget(c_pend, 0, 1)
        grid.addWidget(c_done, 0, 2)
        grid.addWidget(c_fail, 0, 3)
        root.addLayout(grid)

        status_card = QFrame()
        status_card.setObjectName("Card")
        s_lay = QVBoxLayout(status_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_title = QLabel("연동 상태")
        s_title.setStyleSheet("font-size:14px;font-weight:700;")
        s_lay.addWidget(s_title)

        self.lbl_drive = QLabel()
        self.lbl_meta = QLabel()
        self.lbl_gas = QLabel()
        self.lbl_ai = QLabel()
        self.lbl_chrome = QLabel()
        for lbl in (self.lbl_drive, self.lbl_meta, self.lbl_gas, self.lbl_ai, self.lbl_chrome):
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            s_lay.addWidget(lbl)

        btn_row = QHBoxLayout()
        btn_tok = QPushButton("로그인된 Chrome으로 Meta 토큰 갱신")
        btn_tok.setObjectName("SecondaryBtn")
        btn_tok.clicked.connect(self.refresh_token_clicked.emit)
        btn_row.addWidget(btn_tok)
        btn_row.addStretch()
        s_lay.addLayout(btn_row)
        root.addWidget(status_card)
        root.addStretch()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(10_000)
        self.refresh()

    def refresh(self) -> None:
        self.sub_label.setText(
            f"대상 계정: @{self.ctx.config.instagram.target_username} · "
            f"예약: {', '.join(self.ctx.config.schedule.times)} ({self.ctx.config.schedule.timezone}) · "
            f"합성: {self.ctx.config.template.compose_mode.value}"
        )
        nxt = self.ctx.scheduler.next_run_time()
        self.lbl_next.setText(nxt.strftime("%m/%d %H:%M") if nxt else ("일시정지" if self.ctx.scheduler.paused else "비활성"))
        counts = self.ctx.job_repo.summary_counts()
        self.lbl_pending.setText(str(counts.get("PENDING", 0) + counts.get("READY", 0)))
        self.lbl_done.setText(str(counts.get("COMPLETED", 0)))
        self.lbl_failed.setText(str(counts.get("FAILED", 0) + counts.get("PAUSED", 0)))

        snap = self.ctx.secrets.snapshot_status()
        self.lbl_drive.setText(
            f"• Google Drive: {'연결됨' if snap[GOOGLE_OAUTH_TOKEN_JSON] else '미설정'} "
            f"(대기열: {self.ctx.config.drive.queue_folder_name} / 템플릿: {self.ctx.config.drive.templates_folder_name})"
        )
        self.lbl_meta.setText(
            f"• Meta Graph API: {'토큰 저장됨' if snap[META_LONG_LIVED_TOKEN] else '미설정'} (@{self.ctx.config.instagram.target_username})"
        )
        self.lbl_gas.setText(
            f"• Google Apps Script: {'연결됨' if self.ctx.config.gas.web_app_url else '미설정 (로컬 전용 실행)'}"
        )
        ai_modes = []
        if snap[GEMINI_API_KEY]:
            ai_modes.append("Gemini API")
        if snap[CLAUDE_API_KEY]:
            ai_modes.append("Claude API")
        if not ai_modes:
            ai_modes.append("Chrome 웹 Fallback (Gemini/Claude)")
        self.lbl_ai.setText(f"• AI 캡션/템플릿: {', '.join(ai_modes)}")
        cdp_state = "CDP 활성" if self.ctx.chrome.is_cdp_alive(timeout=0.4) else "대기 중 (필요 시 자동 실행)"
        self.lbl_chrome.setText(f"• Google Chrome 제어: {cdp_state} (포트 {self.ctx.config.chrome.debug_port})")
