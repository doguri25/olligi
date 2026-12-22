"""대기열 & 미리보기 뷰."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.caption_rules import extract_hashtags
from olligi.ui.icons import set_themed_icon
from olligi.ui.widgets.flow_layout import FlowLayout
from olligi.ui.widgets.view_helpers import reselect_row

_STATUS_LABELS = {
    "PENDING": "대기",
    "PREPARING": "준비 중",
    "READY": "준비됨",
    "PUBLISHING": "게시 중",
    "COMPLETED": "완료",
    "FAILED": "실패",
    "PAUSED": "일시정지",
}
_TYPE_LABELS = {"IMAGE": "사진", "CAROUSEL": "여러 장", "REELS": "릴스"}


class QueueView(QWidget):
    scan_requested = Signal()
    publish_folder_requested = Signal(str, bool, str)  # folder_id, dry_run, caption_override

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._jobs: list[dict] = []
        self._selected_id = ""
        self._loaded_caption = ""
        theme = ctx.config.ui.theme

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("대기열 및 미리보기")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()
        btn_scan = QPushButton("  드라이브 새로고침")
        btn_scan.setObjectName("SecondaryBtn")
        set_themed_icon(btn_scan, "refresh", "accent", theme=theme)
        btn_scan.clicked.connect(self.scan_requested.emit)
        top.addWidget(btn_scan)
        root.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget(0, 4)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels(["폴더명", "상태", "유형", "오류/비고"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for col in (0, 3):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.table)

        detail = QWidget()
        d_lay = QVBoxLayout(detail)
        d_lay.setContentsMargins(12, 0, 0, 0)
        self.lbl_selected = QLabel("폴더를 선택하세요.")
        self.lbl_selected.setObjectName("SectionTitle")
        self.lbl_selected.setWordWrap(True)
        self.lbl_detail = QLabel("")
        self.lbl_detail.setObjectName("MutedText")
        self.lbl_detail.setWordWrap(True)
        self.caption_edit = QPlainTextEdit()
        self.caption_edit.setPlaceholderText("캡션 미리보기 / 직접 수정 (비우면 .txt 또는 AI 자동 생성)")
        self.caption_edit.textChanged.connect(self._update_counter)
        self.lbl_counter = QLabel("0 / 2200자 · 해시태그 0 / 30")
        self.lbl_counter.setObjectName("MutedText")

        btns = FlowLayout()
        btn_dry = QPushButton("  드라이런 미리보기")
        btn_dry.setObjectName("SecondaryBtn")
        set_themed_icon(btn_dry, "search", theme=theme)
        btn_dry.clicked.connect(lambda: self._emit_action(dry_run=True))
        btn_pub = QPushButton("  선택 폴더 지금 업로드")
        btn_pub.setObjectName("PrimaryBtn")
        set_themed_icon(btn_pub, "send", "on_primary", theme=theme)
        btn_pub.clicked.connect(lambda: self._emit_action(dry_run=False))
        btns.addWidget(btn_dry)
        btns.addWidget(btn_pub)
        self._action_btns = (btn_dry, btn_pub)

        d_lay.addWidget(self.lbl_selected)
        d_lay.addWidget(self.lbl_detail)
        d_lay.addWidget(self.caption_edit, 1)
        d_lay.addWidget(self.lbl_counter)
        d_lay.addLayout(btns)
        splitter.addWidget(detail)
        splitter.setSizes([640, 360])
        root.addWidget(splitter, 1)

        self.refresh()

    def refresh(self) -> None:
        self._jobs = self.ctx.job_repo.list_jobs(limit=200)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._jobs))
        for row, job in enumerate(self._jobs):
            status, mtype = str(job.get("status") or ""), str(job.get("media_type") or "")
            vals = [
                str(job.get("current_name") or ""),
                _STATUS_LABELS.get(status, status),
                _TYPE_LABELS.get(mtype, mtype or "-"),
                str(job.get("last_error_message") or ""),
            ]
            for col, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                cell.setToolTip(val)
                self.table.setItem(row, col, cell)
        self.table.blockSignals(False)
        reselect_row(self.table, self._selected_row())
        self._show_selected()

    def _selected_row(self) -> int | None:
        return next((r for r, j in enumerate(self._jobs) if str(j["drive_folder_id"]) == self._selected_id), None)

    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        new_id = str(self._jobs[rows[0].row()]["drive_folder_id"]) if rows else ""
        if new_id != self._selected_id:
            self._selected_id = new_id
            self._loaded_caption = self.caption_edit.toPlainText()  # 다른 폴더로 옮기면 새 캡션을 불러온다
        self._show_selected()

    def _show_selected(self) -> None:
        row = self._selected_row()
        for btn in self._action_btns:
            btn.setEnabled(row is not None)
        if row is None:
            self._selected_id = ""
            self.lbl_selected.setText("폴더를 선택하세요.")
            self.lbl_detail.setText("왼쪽 목록에서 폴더를 고르면 캡션을 보고 바로 올릴 수 있습니다.")
            self.caption_edit.clear()
            self._loaded_caption = ""
            return
        job = self._jobs[row]
        status = str(job.get("status") or "")
        self.lbl_selected.setText(f"{job.get('current_name')} ({_STATUS_LABELS.get(status, status)})")
        self.lbl_detail.setText(
            f"캡션 출처: {job.get('caption_source') or '-'} · 템플릿 출처: {job.get('template_source') or '-'}"
        )
        # 사용자가 고치던 캡션은 목록이 새로고침되어도 지우지 않는다
        if self.caption_edit.toPlainText() == self._loaded_caption:
            self.caption_edit.setPlainText(job.get("caption_text") or "")
            self._loaded_caption = self.caption_edit.toPlainText()

    def _update_counter(self) -> None:
        text = self.caption_edit.toPlainText()
        tags = len(extract_hashtags(text))
        self.lbl_counter.setText(f"{len(text)} / 2200자 · 해시태그 {tags} / 30")

    def _emit_action(self, dry_run: bool) -> None:
        if self._selected_id:
            self.publish_folder_requested.emit(self._selected_id, dry_run, self.caption_edit.toPlainText().strip())
