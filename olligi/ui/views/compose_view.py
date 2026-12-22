"""앱 내 직접 사진·글 입력 및 예약 게시 스튜디오 뷰 (드래그앤드롭 + 인스타 피드 미리보기)."""

from __future__ import annotations

import html
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QSize, Qt, QTime, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QPainter, QPaintEvent, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.caption_rules import extract_hashtags
from olligi.core.config import AccountProfile, TemplateConfig, get_work_dir
from olligi.core.models import (
    CaptionRequest,
    ComposeMode,
    DirectPostStatus,
    MediaType,
)
from olligi.core.pipeline import copy_media_to_direct_store
from olligi.imaging.composer import render_post_images
from olligi.imaging.normalizer import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from olligi.providers.ai_orchestrator import create_builtin_minimal_frame
from olligi.ui.icons import svg_icon, svg_pixmap, theme_icon_color
from olligi.ui.styles import apply_elevation
from olligi.ui.widgets.account_picker import MacAccountPicker
from olligi.ui.widgets.flow_layout import FlowLayout
from olligi.ui.widgets.view_helpers import reselect_row

_PREVIEW_PLACEHOLDER = "사진을 추가하면 인스타그램\n피드 미리보기가 표시됩니다."


_TYPE_LABELS = {"IMAGE": "사진", "CAROUSEL": "여러 장", "REELS": "릴스"}
_STATUS_LABELS = {"DRAFT": "임시", "SCHEDULED": "예약", "PUBLISHING": "게시 중", "COMPLETED": "완료", "FAILED": "실패", "CANCELLED": "취소"}


def _labeled(text: str, widget: QWidget) -> QWidget:
    """줄바꿈 배치에서 라벨과 입력칸이 떨어지지 않도록 한 덩어리로 묶는다."""
    box = QWidget()
    box.setObjectName("LabeledField")
    box.setStyleSheet("#LabeledField { background: transparent; }")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    lay.addWidget(QLabel(text))
    lay.addWidget(widget)
    return box


class PhotoDropList(QListWidget):
    """이미지/동영상 드래그앤드롭을 지원하는 미디어 첨부 리스트."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setIconSize(QSize(56, 56))
        self.setMinimumHeight(132)
        self.setMaximumHeight(190)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.count() == 0:
            painter = QPainter(self.viewport())
            painter.setOpacity(0.65)
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(
                self.viewport().rect(),
                Qt.AlignmentFlag.AlignCenter,
                "여기에 사진 · 동영상을 끌어다 놓거나\n아래 '파일 선택'을 누르세요",
            )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            paths = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.suffix.lower() in IMAGE_EXTENSIONS or p.suffix.lower() in VIDEO_EXTENSIONS:
                        paths.append(p)
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class ComposeView(QWidget):
    """직접 사진·글을 입력해 예약하거나 즉시 게시하는 스튜디오 화면."""

    publish_direct_requested = Signal(int, bool)  # post_id, dry_run
    ai_caption_requested = Signal(str, list)  # title, image_paths
    schedules_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._media_paths: list[Path] = []
        self._template_path: Path | None = None
        self._scheduled_rows: list[dict] = []
        self._active_account_id = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # 헤더
        header = QHBoxLayout()
        tbox = QVBoxLayout()
        title = QLabel("직접 작성 · 예약 게시")
        title.setObjectName("PageTitle")
        sub = QLabel("Google Drive 없이도 앱에서 사진과 글을 직접 올리고 원하는 날짜·시간에 예약할 수 있습니다.")
        sub.setObjectName("MutedText")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        header.addLayout(tbox, 1)
        self.lbl_count_badge = QLabel("미디어 0 / 10")
        self.lbl_count_badge.setObjectName("BadgeInfo")
        header.addWidget(self.lbl_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)

        # 좌측 작성 패널 (스크롤 가능)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left_scroll = left_scroll
        left_container = QWidget()
        left_lay = QVBoxLayout(left_container)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(12)

        # 1) 미디어 첨부 카드
        media_card = QFrame()
        media_card.setObjectName("Card")
        apply_elevation(media_card, blur=18, alpha=14, offset_y=4)
        mc_lay = QVBoxLayout(media_card)
        mc_lay.setContentsMargins(16, 14, 16, 14)
        mc_lay.setSpacing(8)
        mc_title = QLabel("1. 사진 / 동영상 첨부 (드래그앤드롭 가능)")
        mc_title.setObjectName("SectionTitle")
        mc_lay.addWidget(mc_title)

        self.drop_list = PhotoDropList()
        self.drop_list.files_dropped.connect(self.add_media_files)
        mc_lay.addWidget(self.drop_list)

        m_btns = FlowLayout()
        self.btn_add = QPushButton("  파일 선택")
        self.btn_add.setObjectName("SecondaryBtn")
        self.btn_add.setIconSize(QSize(18, 18))
        self.btn_add.clicked.connect(self._pick_media)
        self.btn_up = QPushButton("  위로")
        self.btn_up.setObjectName("SecondaryBtn")
        self.btn_up.setIconSize(QSize(16, 16))
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_dn = QPushButton("  아래로")
        self.btn_dn.setObjectName("SecondaryBtn")
        self.btn_dn.setIconSize(QSize(16, 16))
        self.btn_dn.clicked.connect(lambda: self._move_selected(1))
        self.btn_rm = QPushButton("  선택 삭제")
        self.btn_rm.setObjectName("DangerBtn")
        self.btn_rm.setIconSize(QSize(17, 17))
        self.btn_rm.clicked.connect(self._remove_selected)
        self.btn_clr = QPushButton("비우기")
        self.btn_clr.setObjectName("SecondaryBtn")
        self.btn_clr.clicked.connect(self.clear_media)
        for b in (self.btn_add, self.btn_up, self.btn_dn, self.btn_rm, self.btn_clr):
            m_btns.addWidget(b)
        mc_lay.addLayout(m_btns)
        left_lay.addWidget(media_card)

        # 2) 글 & 템플릿 카드
        txt_card = QFrame()
        txt_card.setObjectName("Card")
        apply_elevation(txt_card, blur=18, alpha=14, offset_y=4)
        tc_lay = QVBoxLayout(txt_card)
        tc_lay.setContentsMargins(16, 14, 16, 14)
        tc_lay.setSpacing(8)

        tc_head = QHBoxLayout()
        tc_title = QLabel("2. 문구 · 캡션 · 템플릿 설정")
        tc_title.setObjectName("SectionTitle")
        self.btn_ai = QPushButton("  AI 캡션 자동 작성")
        self.btn_ai.setObjectName("ChipBtn")
        self.btn_ai.setIconSize(QSize(17, 17))
        self.btn_ai.clicked.connect(self._request_ai_caption)
        tc_head.addWidget(tc_title)
        tc_head.addStretch()
        tc_head.addWidget(self.btn_ai)
        tc_lay.addLayout(tc_head)

        self.ed_title = QLineEdit()
        self.ed_title.setPlaceholderText("게시물 제목 / 사진 위 헤드라인 (예: 오늘의 카페 추천)")
        self.ed_title.textChanged.connect(self._refresh_caption_preview)
        tc_lay.addWidget(self.ed_title)

        opt_row = FlowLayout()
        self.cb_account = MacAccountPicker(
            compact=True,
            show_add_action=False,
            theme=ctx.config.ui.theme,
        )
        self.cb_account.currentIndexChanged.connect(self._refresh_caption_preview)
        self.cb_account.currentIndexChanged.connect(lambda _: self.update_preview())  # 워터마크가 계정마다 다르다
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("Mode 1 · PNG 프레임+텍스트", ComposeMode.MODE_1.value)
        self.cb_mode.addItem("Mode 2 · 카드뉴스 레이아웃", ComposeMode.MODE_2.value)
        self.cb_mode.addItem("Mode 3 · 비율보정+워터마크", ComposeMode.MODE_3.value)
        self.cb_mode.setCurrentIndex(max(0, self.cb_mode.findData(ctx.config.template.compose_mode.value)))

        self.cb_aspect = QComboBox()
        self.cb_aspect.addItems(["4:5", "1:1", "1.91:1"])
        if ctx.config.template.aspect_ratio in ("4:5", "1:1", "1.91:1"):
            self.cb_aspect.setCurrentText(ctx.config.template.aspect_ratio)

        btn_tpl = QPushButton("전용 템플릿 선택…")
        btn_tpl.setObjectName("SecondaryBtn")
        btn_tpl.clicked.connect(self._pick_template)
        self.lbl_tpl = QLabel("기본 자동 템플릿")
        self.lbl_tpl.setObjectName("MutedText")
        self.lbl_tpl.setMinimumWidth(1)  # 긴 파일명이 최소 폭을 늘려 가로로 잘리지 않게 (전체 이름은 툴팁)

        opt_row.addWidget(_labeled("계정", self.cb_account))
        opt_row.addWidget(self.cb_mode)
        opt_row.addWidget(self.cb_aspect)
        opt_row.addWidget(btn_tpl)
        opt_row.addWidget(self.lbl_tpl)
        tc_lay.addLayout(opt_row)

        self.ed_caption = QPlainTextEdit()
        self.ed_caption.setMinimumHeight(130)
        self.ed_caption.setPlaceholderText("여기에 인스타그램 캡션과 #해시태그를 입력하세요.\n(비워두고 예약하면 업로드 시점에 AI가 자동 생성합니다.)")
        self.ed_caption.textChanged.connect(self._update_counter)
        tc_lay.addWidget(self.ed_caption)

        self.lbl_counter = QLabel("0 / 2,200자 · 해시태그 0 / 30")
        self.lbl_counter.setObjectName("MutedText")
        tc_lay.addWidget(self.lbl_counter)
        left_lay.addWidget(txt_card)

        # 3) 예약 일시 카드
        sched_card = QFrame()
        sched_card.setObjectName("Card")
        apply_elevation(sched_card, blur=18, alpha=14, offset_y=4)
        sc_lay = QVBoxLayout(sched_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(10)
        sc_title = QLabel("3. 업로드 예약 일시")
        sc_title.setObjectName("SectionTitle")
        sc_lay.addWidget(sc_title)

        dt_row = FlowLayout()
        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.time_edit = QTimeEdit(QTime(18, 0))
        self.time_edit.setDisplayFormat("HH:mm")
        self.chk_sync_drive = QCheckBox("완료 시 Google Drive 대기열에 '_완료' 백업")
        self.chk_sync_drive.setChecked(True)
        dt_row.addWidget(_labeled("날짜", self.date_edit))
        dt_row.addWidget(_labeled("시각", self.time_edit))
        dt_row.addWidget(self.chk_sync_drive)
        sc_lay.addLayout(dt_row)

        preset_row = FlowLayout()
        for label, handler in [
            ("+10분 뒤", lambda: self._set_offset_minutes(10)),
            ("오늘 12:00", lambda: self._set_today_hhmm(12, 0)),
            ("오늘 18:00", lambda: self._set_today_hhmm(18, 0)),
            ("오늘 21:00", lambda: self._set_today_hhmm(21, 0)),
            ("내일 12:00", lambda: self._set_tomorrow_hhmm(12, 0)),
        ]:
            b = QPushButton(label)
            b.setObjectName("ChipBtn")
            b.clicked.connect(handler)
            preset_row.addWidget(b)
        sc_lay.addLayout(preset_row)

        action_row = FlowLayout(spacing=10)
        self.btn_preview = QPushButton("  미리보기 합성")
        self.btn_preview.setObjectName("SecondaryBtn")
        self.btn_preview.setIconSize(QSize(18, 18))
        self.btn_preview.clicked.connect(self.update_preview)
        self.btn_schedule = QPushButton("  예약 등록")
        self.btn_schedule.setObjectName("PrimaryBtn")
        self.btn_schedule.setIconSize(QSize(18, 18))
        self.btn_schedule.clicked.connect(lambda: self._submit(publish_now=False))
        self.btn_now = QPushButton("  지금 바로 게시")
        self.btn_now.setObjectName("SecondaryBtn")
        self.btn_now.setIconSize(QSize(18, 18))
        self.btn_now.clicked.connect(lambda: self._submit(publish_now=True))
        action_row.addWidget(self.btn_preview)
        action_row.addWidget(self.btn_now)
        action_row.addWidget(self.btn_schedule)
        sc_lay.addLayout(action_row)
        left_lay.addWidget(sched_card)

        left_lay.addStretch()
        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        # 우측: 인스타 피드 미리보기 + 예약 목록
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 0, 0, 0)
        right_lay.setSpacing(12)

        insta = QFrame()
        insta.setObjectName("InstaPreviewCard")
        apply_elevation(insta, blur=20, alpha=18, offset_y=6)
        in_lay = QVBoxLayout(insta)
        in_lay.setContentsMargins(14, 12, 14, 12)
        in_lay.setSpacing(8)

        in_head = QHBoxLayout()
        avatar = QLabel("올")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(28, 28)
        avatar.setStyleSheet(
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #f59e0b,stop:0.5 #ec4899,stop:1 #6366f1);"
            "color:white;font-weight:800;border-radius:14px;font-size:12px;"
        )
        self.lbl_insta_user = QLabel(f"@{ctx.config.instagram.target_username}")
        self.lbl_insta_user.setStyleSheet("font-weight:700;")
        self.lbl_insta_meta = QLabel("미리보기")
        self.lbl_insta_meta.setObjectName("MutedText")
        # 긴 계정명 · 동영상 파일명이 오른쪽 영역 최소 폭을 늘려 잘리지 않게 (전체 텍스트는 툴팁)
        self.lbl_insta_user.setMinimumWidth(1)
        self.lbl_insta_meta.setMinimumWidth(1)
        in_head.addWidget(avatar)
        in_head.addWidget(self.lbl_insta_user)
        in_head.addStretch()
        in_head.addWidget(self.lbl_insta_meta)
        in_lay.addLayout(in_head)

        self.preview_img = QLabel(_PREVIEW_PLACEHOLDER)
        self.preview_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_img.setMinimumSize(290, 290)
        self.preview_img.setMaximumHeight(340)
        self.preview_img.setStyleSheet("border-radius:10px;color:#94a3b8;font-size:12px;")
        in_lay.addWidget(self.preview_img)

        in_icons_row = QHBoxLayout()
        in_icons_row.setSpacing(14)
        self.ic_heart = QLabel()
        self.ic_comment = QLabel()
        self.ic_share = QLabel()
        self.ic_bookmark = QLabel()
        in_icons_row.addWidget(self.ic_heart)
        in_icons_row.addWidget(self.ic_comment)
        in_icons_row.addWidget(self.ic_share)
        in_icons_row.addStretch()
        in_icons_row.addWidget(self.ic_bookmark)
        in_lay.addLayout(in_icons_row)

        self.lbl_preview_cap = QLabel(f"<b>@{ctx.config.instagram.target_username}</b> 캡션 미리보기…")
        self.lbl_preview_cap.setWordWrap(True)
        self.lbl_preview_cap.setStyleSheet("font-size:12px;")
        in_lay.addWidget(self.lbl_preview_cap)
        right_lay.addWidget(insta)

        # 예약 목록 카드
        list_card = QFrame()
        list_card.setObjectName("Card")
        lc_lay = QVBoxLayout(list_card)
        lc_lay.setContentsMargins(14, 12, 14, 12)
        lc_lay.setSpacing(8)
        lc_head = QHBoxLayout()
        lc_title = QLabel("예약 / 직접 게시 목록")
        lc_title.setObjectName("SectionTitle")
        btn_ref = QPushButton("새로고침")
        btn_ref.setObjectName("ChipBtn")
        btn_ref.clicked.connect(self.refresh)
        lc_head.addWidget(lc_title)
        lc_head.addStretch()
        lc_head.addWidget(btn_ref)
        lc_lay.addLayout(lc_head)

        self.table = QTableWidget(0, 4)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setHorizontalHeaderLabels(["예약 시각", "제목", "유형", "상태"])
        hdr = self.table.horizontalHeader()
        for col in (0, 2, 3):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._update_row_buttons)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(170)
        lc_lay.addWidget(self.table)

        tb_btns = QHBoxLayout()
        btn_pub_sel = QPushButton("선택 건 지금 게시")
        btn_pub_sel.setObjectName("SecondaryBtn")
        btn_pub_sel.clicked.connect(self._publish_selected)
        btn_del_sel = QPushButton("예약 취소 · 삭제")
        btn_del_sel.setObjectName("DangerBtn")
        btn_del_sel.clicked.connect(self._delete_selected)
        tb_btns.addWidget(btn_pub_sel)
        tb_btns.addWidget(btn_del_sel)
        self._row_btns = (btn_pub_sel, btn_del_sel)
        tb_btns.addStretch()
        lc_lay.addLayout(tb_btns)
        right_lay.addWidget(list_card, 1)

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setWidget(right)
        self.right_scroll = right_scroll
        splitter.addWidget(right_scroll)
        splitter.setSizes([600, 420])
        root.addWidget(splitter, 1)

        self._set_default_next_slot()
        self.refresh_icons(ctx.config.ui.theme)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._fit_scroll_min_widths()

    def _fit_scroll_min_widths(self) -> None:
        """가로 스크롤을 끈 영역이 내용보다 좁아져 잘리지 않도록 분할창 최소 폭을 내용에 맞춘다."""
        for sa in (self.left_scroll, self.right_scroll):
            inner = sa.widget()
            inner.ensurePolished()
            sa.setMinimumWidth(inner.minimumSizeHint().width() + sa.verticalScrollBar().sizeHint().width() + 2 * sa.frameWidth())

    def refresh_icons(self, theme: str = "light") -> None:
        fg = theme_icon_color(theme, "default")
        acc = theme_icon_color(theme, "accent")
        dng = theme_icon_color(theme, "danger")
        self.btn_add.setIcon(svg_icon("photo", acc, 18))
        self.btn_up.setIcon(svg_icon("up", fg, 16))
        self.btn_dn.setIcon(svg_icon("down", fg, 16))
        self.btn_rm.setIcon(svg_icon("trash", dng, 17))
        self.btn_ai.setIcon(svg_icon("sparkles", acc, 17))
        self.btn_preview.setIcon(svg_icon("studio", fg, 18))
        self.btn_now.setIcon(svg_icon("send", acc, 18))
        self.btn_schedule.setIcon(svg_icon("calendar", "#ffffff", 18))
        self.ic_heart.setPixmap(svg_pixmap("heart", fg, 22))
        self.ic_comment.setPixmap(svg_pixmap("comment", fg, 22))
        self.ic_share.setPixmap(svg_pixmap("share", fg, 22))
        self.ic_bookmark.setPixmap(svg_pixmap("bookmark", fg, 22))
        self.cb_account.set_theme(theme)

    def _tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.ctx.config.schedule.timezone)
        except Exception:
            return ZoneInfo("Asia/Seoul")

    def _set_default_next_slot(self) -> None:
        now = datetime.now(self._tz()) + timedelta(hours=1)
        self.date_edit.setDate(QDate(now.year, now.month, now.day))
        self.time_edit.setTime(QTime(now.hour, 0))

    def _set_offset_minutes(self, minutes: int) -> None:
        dt = datetime.now(self._tz()) + timedelta(minutes=minutes)
        self.date_edit.setDate(QDate(dt.year, dt.month, dt.day))
        self.time_edit.setTime(QTime(dt.hour, dt.minute))

    def _set_today_hhmm(self, h: int, m: int) -> None:
        now = datetime.now(self._tz())
        self.date_edit.setDate(QDate(now.year, now.month, now.day))
        self.time_edit.setTime(QTime(h, m))

    def _set_tomorrow_hhmm(self, h: int, m: int) -> None:
        dt = datetime.now(self._tz()) + timedelta(days=1)
        self.date_edit.setDate(QDate(dt.year, dt.month, dt.day))
        self.time_edit.setTime(QTime(h, m))

    def add_media_files(self, paths: list[Path]) -> None:
        for p in paths:
            if not p.exists():
                continue
            if len(self._media_paths) >= 10:
                break
            if p not in self._media_paths:
                self._media_paths.append(p)
        self._rebuild_media_list()
        self.update_preview()

    def _pick_media(self) -> None:
        flt = "미디어 (*.jpg *.jpeg *.png *.webp *.heic *.mp4 *.mov)"
        files, _ = QFileDialog.getOpenFileNames(self, "사진/동영상 선택", "", flt)
        if files:
            self.add_media_files([Path(f) for f in files])

    def _pick_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "전용 템플릿 선택", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            self._template_path = Path(path)
            self.lbl_tpl.setText(self._template_path.name)
            self.lbl_tpl.setToolTip(str(self._template_path))
            self.update_preview()

    def _move_selected(self, delta: int) -> None:
        row = self.drop_list.currentRow()
        if row < 0:
            return
        target = row + delta
        if not (0 <= target < len(self._media_paths)):
            return
        self._media_paths[row], self._media_paths[target] = self._media_paths[target], self._media_paths[row]
        self._rebuild_media_list()
        self.drop_list.setCurrentRow(target)
        self.update_preview()

    def _remove_selected(self) -> None:
        row = self.drop_list.currentRow()
        if 0 <= row < len(self._media_paths):
            self._media_paths.pop(row)
            self._rebuild_media_list()
            self.update_preview()

    def clear_media(self) -> None:
        self._media_paths.clear()
        self._rebuild_media_list()
        self.update_preview()

    def _rebuild_media_list(self) -> None:
        self.drop_list.clear()
        for idx, p in enumerate(self._media_paths, start=1):
            item = QListWidgetItem(f"{idx:02d}. {p.name}")
            if p.suffix.lower() in IMAGE_EXTENSIONS:
                pix = QPixmap(str(p))
                if not pix.isNull():
                    item.setIcon(QIcon(pix.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)))
            self.drop_list.addItem(item)
        self.lbl_count_badge.setText(f"미디어 {len(self._media_paths)} / 10")

    def _update_counter(self) -> None:
        text = self.ed_caption.toPlainText()
        tags = len(extract_hashtags(text))
        self.lbl_counter.setText(f"{len(text):,} / 2,200자 · 해시태그 {tags} / 30")
        self._refresh_caption_preview()

    def _selected_account(self) -> AccountProfile:
        return self.ctx.config.get_account(str(self.cb_account.currentData() or "")) or self.ctx.get_active_account()

    def _refresh_caption_preview(self) -> None:
        cap = self.ed_caption.toPlainText().strip() or self.ed_title.text().strip() or "캡션 미리보기…"
        shown = cap[:140] + ("…" if len(cap) > 140 else "")
        user = self._selected_account().username.lstrip("@")
        self.lbl_insta_user.setText(f"@{user}")
        self.lbl_insta_user.setToolTip(f"@{user}")
        self.lbl_preview_cap.setText(f"<b>@{user}</b> {html.escape(shown).replace(chr(10), '<br>')}")

    def _request_ai_caption(self) -> None:
        title = self.ed_title.text().strip() or "오늘의 기록"
        imgs = [p for p in self._media_paths if p.suffix.lower() in IMAGE_EXTENSIONS]
        self.ai_caption_requested.emit(title, imgs)

    def set_generated_caption(self, text: str) -> None:
        self.ed_caption.setPlainText(text)

    def update_preview(self) -> None:
        imgs = [p for p in self._media_paths if p.suffix.lower() in IMAGE_EXTENSIONS]
        self.preview_img.setToolTip("")
        self.lbl_insta_meta.setToolTip("")
        if not imgs:
            vids = [p for p in self._media_paths if p.suffix.lower() in VIDEO_EXTENSIONS]
            if vids:
                self.preview_img.setPixmap(svg_pixmap("video", "#6366f1", 48))
                self.preview_img.setToolTip(f"릴스 동영상: {vids[0].name}")
                self.lbl_insta_meta.setText(f"REELS · {vids[0].name}")
                self.lbl_insta_meta.setToolTip(vids[0].name)
            else:
                self.preview_img.clear()
                self.preview_img.setText(_PREVIEW_PLACEHOLDER)
                self.lbl_insta_meta.setText("미리보기")
            return

        out_dir = get_work_dir() / "_compose_preview"
        out_dir.mkdir(parents=True, exist_ok=True)
        tpl = self._template_path
        if not tpl or not tpl.exists():
            tpl = create_builtin_minimal_frame(1080, 1350, out_dir / "builtin_preview.png")

        cfg = TemplateConfig(
            compose_mode=ComposeMode(self.cb_mode.currentData()),
            aspect_ratio=self.cb_aspect.currentText(),  # type: ignore[arg-type]
            enable_text_overlay=self.ctx.config.template.enable_text_overlay,
            watermark_text=self._selected_account().watermark_text,
            watermark_position=self.ctx.config.template.watermark_position,
            watermark_opacity=self.ctx.config.template.watermark_opacity,
            custom_font_path=self.ctx.config.template.custom_font_path,
        )
        try:
            assets = render_post_images(
                [imgs[0]],
                tpl,
                out_dir,
                self.ed_title.text().strip(),
                cfg,
            )
        except Exception as exc:
            self.preview_img.clear()
            self.preview_img.setText("미리보기를 만들 수 없습니다.\n사진 파일이 손상되지 않았는지 확인해 주세요.")
            self.preview_img.setToolTip(str(exc))
            self.lbl_insta_meta.setText("미리보기 오류")
            return
        if assets:
            pix = QPixmap(str(assets[0].rendered_path))
            self.preview_img.setPixmap(
                pix.scaled(
                    self.preview_img.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            kind = "CAROUSEL" if len(imgs) >= 2 else "IMAGE"
            self.lbl_insta_meta.setText(f"{kind} · {len(imgs)}장")

    def _scheduled_datetime(self) -> datetime:
        d, t = self.date_edit.date(), self.time_edit.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), tzinfo=self._tz())

    def create_post_record(self, publish_now: bool = False) -> int | None:
        """현재 입력 폼으로부터 DB에 직접 예약 레코드를 생성한다 (테스트 가능하도록 팝업 분리)."""
        if not self._media_paths:
            return None
        sched_dt = datetime.now(self._tz()) if publish_now else self._scheduled_datetime()

        title = self.ed_title.text().strip() or f"예약_{sched_dt.strftime('%m%d_%H%M')}"
        post_key = f"dp_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
        copied = copy_media_to_direct_store(post_key, self._media_paths)
        if not copied:
            return None

        videos = [p for p in copied if p.suffix.lower() in VIDEO_EXTENSIONS]
        if videos and self.ctx.config.instagram.reels_enabled:
            mtype = MediaType.REELS.value
        elif len(copied) >= 2:
            mtype = MediaType.CAROUSEL.value
        else:
            mtype = MediaType.IMAGE.value

        target_acc_id = str(self.cb_account.currentData() or self.ctx.get_active_account().id)
        post_id = self.ctx.direct_repo.create(
            account_id=target_acc_id,
            title=title,
            caption_text=self.ed_caption.toPlainText().strip(),
            media_paths=[str(p) for p in copied],
            media_type=mtype,
            compose_mode=str(self.cb_mode.currentData()),
            aspect_ratio=self.cb_aspect.currentText(),
            template_path=str(self._template_path) if self._template_path else None,
            headline_text=self.ed_title.text().strip(),
            scheduled_at=sched_dt.isoformat(),
            sync_to_drive=self.chk_sync_drive.isChecked(),
            # 바로 게시할 건을 예약으로 저장하면 스케줄러도 같은 글을 동시에 올린다
            status=(DirectPostStatus.DRAFT if publish_now else DirectPostStatus.SCHEDULED).value,
        )
        if not publish_now:
            self.ctx.scheduler.schedule_direct_post(post_id, sched_dt)
        self.schedules_changed.emit()
        self.refresh()
        return post_id

    def _submit(self, publish_now: bool) -> None:
        if not self._media_paths:
            QMessageBox.information(self, "미디어 필요", "업로드할 사진 또는 동영상을 1개 이상 추가해 주세요.")
            return
        if any(p.suffix.lower() in VIDEO_EXTENSIONS for p in self._media_paths):
            if not self.ctx.config.instagram.reels_enabled:
                QMessageBox.warning(
                    self, "릴스 꺼짐", "동영상을 올리려면 설정 → 게시물 · 템플릿에서 '릴스 업로드 허용'을 켜 주세요."
                )
                return
            if len(self._media_paths) > 1:
                QMessageBox.warning(
                    self, "동영상은 하나만", "릴스는 동영상 1개만 올릴 수 있습니다. 다른 사진 · 동영상을 빼 주세요."
                )
                return
        if not publish_now and self._scheduled_datetime() <= datetime.now(self._tz()):
            QMessageBox.warning(self, "지난 시각", "예약 시각이 이미 지났습니다. 앞으로의 날짜와 시각을 골라 주세요.")
            return
        post_id = self.create_post_record(publish_now=publish_now)
        if post_id is None:
            QMessageBox.warning(self, "저장 실패", "첨부 파일을 저장하지 못했습니다.")
            return
        if publish_now:
            self.publish_direct_requested.emit(post_id, False)
        else:
            QMessageBox.information(
                self,
                "예약 등록 완료",
                f"{self.date_edit.date().toString('yyyy-MM-dd')} {self.time_edit.time().toString('HH:mm')} 에 업로드 예약되었습니다.",
            )
            self.ed_title.clear()
            self.ed_caption.clear()
            self.clear_media()

    def _sync_account_combo(self) -> None:
        active_id = self.ctx.get_active_account().id
        prev = self.cb_account.currentData() or active_id
        if active_id != self._active_account_id:  # 사이드바에서 계정을 바꾸면 작성 계정도 따라간다
            self._active_account_id = prev = active_id
        self.cb_account.blockSignals(True)
        self.cb_account.clear()
        if self.ctx.config.get_account(prev) is None:
            prev = active_id  # 고른 계정이 삭제됐다
        sel = 0
        for idx, acc in enumerate(self.ctx.config.accounts):
            self.cb_account.addItem(
                acc.display_label(),
                acc.id,
                username=acc.username,
                subtitle=acc.label or acc.page_name or "Instagram",
            )
            if acc.id == prev:
                sel = idx
        self.cb_account.setCurrentIndex(sel)
        self.cb_account.blockSignals(False)

    def refresh(self) -> None:
        self._sync_account_combo()
        self._refresh_caption_preview()
        selected_id = self._selected_post_id()
        self._scheduled_rows = self.ctx.direct_repo.list_posts(limit=100)
        self.table.setRowCount(len(self._scheduled_rows))
        for r, row in enumerate(self._scheduled_rows):
            when = str(row.get("scheduled_at") or "")[:16].replace("T", " ")
            if when[:4] == str(datetime.now().year):
                when = when[5:]  # 좁은 목록에서 제목 칸을 넓히려고 올해 연도는 생략
            acc = self.ctx.config.get_account(str(row.get("account_id") or "default"))
            title_cell = f"{row.get('title', '')} · @{acc.username}" if acc else row.get("title", "")
            mtype, status = str(row.get("media_type", "")), str(row.get("status", ""))
            vals = [when, title_cell, _TYPE_LABELS.get(mtype, mtype), _STATUS_LABELS.get(status, status)]
            error = str(row.get("last_error") or "") if status == DirectPostStatus.FAILED.value else ""
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(str(v))
                cell.setToolTip(error or str(v))
                self.table.setItem(r, c, cell)
        reselect_row(self.table, next((r for r, p in enumerate(self._scheduled_rows) if p["id"] == selected_id), None))
        self._update_row_buttons()

    def _selected_post_id(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        return int(self._scheduled_rows[rows[0].row()]["id"]) if rows else None

    def _update_row_buttons(self) -> None:
        for btn in self._row_btns:
            btn.setEnabled(self._selected_post_id() is not None)

    def _publish_selected(self) -> None:
        post_id = self._selected_post_id()
        if post_id is not None:
            self.publish_direct_requested.emit(post_id, False)

    def _delete_selected(self) -> None:
        post_id = self._selected_post_id()
        if post_id is None:
            return
        self.ctx.scheduler.cancel_direct_post(post_id)
        self.ctx.direct_repo.delete(post_id)
        self.schedules_changed.emit()
        self.refresh()
