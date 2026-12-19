"""대시보드 뷰: 그라데이션 히어로 상태 카드, KPI 지표, 시각적 연동 배지."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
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
from olligi.ui.icons import svg_icon, theme_icon_color
from olligi.ui.styles import apply_elevation


def _make_card(title: str, value: str = "-", accent: str = "#6366f1") -> tuple[QFrame, QLabel]:
    card = QFrame()
    card.setObjectName("Card")
    apply_elevation(card, blur=18, alpha=14, offset_y=4)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(6)
    dot_row = QHBoxLayout()
    dot = QLabel("●")
    dot.setStyleSheet(f"color:{accent};font-size:10px;")
    lbl_t = QLabel(title)
    lbl_t.setObjectName("CardTitle")
    dot_row.addWidget(dot)
    dot_row.addWidget(lbl_t)
    dot_row.addStretch()
    lbl_v = QLabel(value)
    lbl_v.setObjectName("CardValue")
    lay.addLayout(dot_row)
    lay.addWidget(lbl_v)
    return card, lbl_v


def _status_row(title: str) -> tuple[QHBoxLayout, QLabel, QLabel]:
    row = QHBoxLayout()
    lbl_name = QLabel(title)
    lbl_name.setStyleSheet("font-weight:700;min-width:175px;font-size:15px;")
    lbl_detail = QLabel("")
    lbl_detail.setObjectName("MutedText")
    lbl_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    badge = QLabel("-")
    badge.setObjectName("BadgeInfo")
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    row.addWidget(lbl_name)
    row.addWidget(lbl_detail, 1)
    row.addWidget(badge)
    return row, lbl_detail, badge


def _set_badge(badge: QLabel, text: str, kind: str) -> None:
    obj = {"ok": "BadgeOk", "warn": "BadgeWarn", "err": "BadgeErr"}.get(kind, "BadgeInfo")
    badge.setText(text)
    badge.setObjectName(obj)
    badge.style().unpolish(badge)
    badge.style().polish(badge)


class DashboardView(QWidget):
    run_now_clicked = Signal()
    dry_run_clicked = Signal()
    open_wizard_clicked = Signal()
    refresh_token_clicked = Signal()
    open_compose_clicked = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(18)

        # 그라데이션 히어로 카드
        hero = QFrame()
        hero.setObjectName("HeroCard")
        apply_elevation(hero, blur=26, alpha=38, offset_y=8)
        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(26, 24, 26, 22)
        h_lay.setSpacing(8)

        hero_top = QHBoxLayout()
        t_box = QVBoxLayout()
        self.lbl_hero_title = QLabel("올리기도우미 스튜디오")
        self.lbl_hero_title.setObjectName("HeroTitle")
        self.sub_label = QLabel("")
        self.sub_label.setObjectName("HeroSub")
        t_box.addWidget(self.lbl_hero_title)
        t_box.addWidget(self.sub_label)
        hero_top.addLayout(t_box)
        hero_top.addStretch()

        self.lbl_hero_next = QLabel("다음 예약 확인 중")
        self.lbl_hero_next.setStyleSheet(
            "background:rgba(255,255,255,0.2);color:#ffffff;border-radius:14px;padding:7px 14px;font-weight:700;"
        )
        hero_top.addWidget(self.lbl_hero_next, alignment=Qt.AlignmentFlag.AlignTop)
        h_lay.addLayout(hero_top)

        h_lay.addSpacing(8)
        cta_row = QHBoxLayout()
        cta_row.setSpacing(10)
        self.btn_compose = QPushButton("  직접 작성 · 예약")
        self.btn_compose.setObjectName("HeroBtn")
        self.btn_compose.setIconSize(QSize(19, 19))
        self.btn_compose.clicked.connect(self.open_compose_clicked.emit)
        self.btn_run = QPushButton("  지금 1건 업로드")
        self.btn_run.setObjectName("HeroGhostBtn")
        self.btn_run.setIconSize(QSize(19, 19))
        self.btn_run.clicked.connect(self.run_now_clicked.emit)
        self.btn_dry = QPushButton("  드라이런 테스트")
        self.btn_dry.setObjectName("HeroGhostBtn")
        self.btn_dry.setIconSize(QSize(19, 19))
        self.btn_dry.clicked.connect(self.dry_run_clicked.emit)
        self.btn_wizard = QPushButton("  초기 설정 마법사")
        self.btn_wizard.setObjectName("HeroGhostBtn")
        self.btn_wizard.setIconSize(QSize(19, 19))
        self.btn_wizard.clicked.connect(self.open_wizard_clicked.emit)
        for b in (self.btn_compose, self.btn_run, self.btn_dry, self.btn_wizard):
            cta_row.addWidget(b)
        cta_row.addStretch()
        h_lay.addLayout(cta_row)
        root.addWidget(hero)

        # KPI 4카드
        grid = QGridLayout()
        grid.setSpacing(14)
        c_next, self.lbl_next = _make_card("다음 예약 시각", "-", "#6366f1")
        c_direct, self.lbl_direct = _make_card("직접 예약 대기", "0", "#ec4899")
        c_pend, self.lbl_pending = _make_card("드라이브 대기 폴더", "0", "#f59e0b")
        c_done, self.lbl_done = _make_card("누적 게시 완료", "0", "#10b981")
        grid.addWidget(c_next, 0, 0)
        grid.addWidget(c_direct, 0, 1)
        grid.addWidget(c_pend, 0, 2)
        grid.addWidget(c_done, 0, 3)
        root.addLayout(grid)

        # 연동 상태 카드
        status_card = QFrame()
        status_card.setObjectName("Card")
        apply_elevation(status_card, blur=18, alpha=14, offset_y=4)
        s_lay = QVBoxLayout(status_card)
        s_lay.setContentsMargins(20, 18, 20, 18)
        s_lay.setSpacing(12)

        s_head = QHBoxLayout()
        s_title = QLabel("시스템 · 서비스 연동 상태")
        s_title.setObjectName("SectionTitle")
        self.btn_tok = QPushButton("  계정 추가 · 토큰 갱신")
        self.btn_tok.setObjectName("SecondaryBtn")
        self.btn_tok.setIconSize(QSize(18, 18))
        self.btn_tok.clicked.connect(self.refresh_token_clicked.emit)
        s_head.addWidget(s_title)
        s_head.addStretch()
        s_head.addWidget(self.btn_tok)
        s_lay.addLayout(s_head)

        r1, self.lbl_drive, self.bdg_drive = _status_row("Google Drive")
        r2, self.lbl_meta, self.bdg_meta = _status_row("Meta Graph API")
        r3, self.lbl_gas, self.bdg_gas = _status_row("Google Apps Script")
        r4, self.lbl_ai, self.bdg_ai = _status_row("AI 캡션 · 템플릿")
        r5, self.lbl_browser, self.bdg_browser = _status_row("브라우저 제어 엔진")
        for r in (r1, r2, r3, r4, r5):
            s_lay.addLayout(r)

        root.addWidget(status_card)
        root.addStretch()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(10_000)
        self.refresh_icons(ctx.config.ui.theme)
        self.refresh()

    def refresh_icons(self, theme: str = "light") -> None:
        self.btn_compose.setIcon(svg_icon("compose", "#4338ca", 19))
        self.btn_run.setIcon(svg_icon("send", "#ffffff", 19))
        self.btn_dry.setIcon(svg_icon("search", "#ffffff", 19))
        self.btn_wizard.setIcon(svg_icon("wand", "#ffffff", 19))
        self.btn_tok.setIcon(svg_icon("key", theme_icon_color(theme, "accent"), 18))

    def refresh(self) -> None:
        cfg = self.ctx.config
        self.sub_label.setText(
            f"@{cfg.instagram.target_username} · 정기 예약: {', '.join(cfg.schedule.times) or '없음'} "
            f"({cfg.schedule.timezone}) · 합성: {cfg.template.compose_mode.value}"
        )
        nxt = self.ctx.scheduler.next_run_time()
        next_str = nxt.strftime("%m/%d %H:%M") if nxt else ("일시정지" if self.ctx.scheduler.paused else "비활성")
        self.lbl_next.setText(next_str)
        self.lbl_hero_next.setText(f"다음 업로드 · {next_str}")

        counts = self.ctx.job_repo.summary_counts()
        self.lbl_pending.setText(str(counts.get("PENDING", 0) + counts.get("READY", 0)))
        self.lbl_direct.setText(str(self.ctx.direct_repo.count_scheduled()))
        total_done = counts.get("COMPLETED", 0) + self.ctx.direct_repo.count_completed()
        self.lbl_done.setText(str(total_done))

        snap = self.ctx.secrets.snapshot_status()
        if snap[GOOGLE_OAUTH_TOKEN_JSON]:
            self.lbl_drive.setText(f"대기열: {cfg.drive.queue_folder_name} / 템플릿: {cfg.drive.templates_folder_name}")
            _set_badge(self.bdg_drive, "연결됨", "ok")
        else:
            self.lbl_drive.setText(f"폴더 설정: {cfg.drive.queue_folder_name} (OAuth 미인증)")
            _set_badge(self.bdg_drive, "설정 필요", "warn")

        if snap[META_LONG_LIVED_TOKEN]:
            self.lbl_meta.setText(f"@{cfg.instagram.target_username} 장기 토큰 Keyring 저장 완료")
            _set_badge(self.bdg_meta, "연결됨", "ok")
        else:
            self.lbl_meta.setText(f"@{cfg.instagram.target_username} 액세스 토큰 미등록")
            _set_badge(self.bdg_meta, "설정 필요", "warn")

        if cfg.gas.web_app_url:
            self.lbl_gas.setText("PC 오프라인 시 15분 백업 트리거 연동됨")
            _set_badge(self.bdg_gas, "연동됨", "ok")
        else:
            self.lbl_gas.setText("미설정 (로컬 스케줄러 단독 동작)")
            _set_badge(self.bdg_gas, "로컬 전용", "info")

        ai_modes = []
        if snap[GEMINI_API_KEY]:
            ai_modes.append("Gemini API")
        if snap[CLAUDE_API_KEY]:
            ai_modes.append("Claude API")
        if ai_modes:
            self.lbl_ai.setText(f"API 우선 ({', '.join(ai_modes)}) → 실패 시 브라우저 웹 Fallback")
            _set_badge(self.bdg_ai, "API 활성", "ok")
        else:
            self.lbl_ai.setText("API 키 없음 → 브라우저 웹(Gemini/Claude) 자동 전환")
            _set_badge(self.bdg_ai, "웹 Fallback", "info")

        engine = self.ctx.chrome.active_engine_label()
        if self.ctx.chrome.is_cdp_alive(timeout=0.35):
            self.lbl_browser.setText(f"{engine} · CDP 포트 {cfg.chrome.debug_port} 활성")
            _set_badge(self.bdg_browser, "활성", "ok")
        elif self.ctx.chrome.is_browser_ready():
            self.lbl_browser.setText(f"{engine} · 사용 준비 완료")
            _set_badge(self.bdg_browser, "준비됨", "ok")
        else:
            self.lbl_browser.setText(f"{engine} · 브라우저 설치 또는 경로 지정 필요")
            _set_badge(self.bdg_browser, "설치 필요", "warn")
