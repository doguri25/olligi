"""대기열 & 미리보기 뷰."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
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
from olligi.ui.icons import svg_icon


class QueueView(QWidget):
    scan_requested = Signal()
    publish_folder_requested = Signal(str, bool, str)  # folder_id, dry_run, caption_override

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._jobs: list[dict] = []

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
        btn_scan.setIcon(svg_icon("refresh", "#4f46e5", 18))
        btn_scan.setIconSize(QSize(18, 18))
        btn_scan.clicked.connect(self.scan_requested.emit)
        top.addWidget(btn_scan)
        root.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget(0, 6)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setHorizontalHeaderLabels(["폴더명", "상태", "유형", "캡션 출처", "템플릿 출처", "오류/비고"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)
        splitter.addWidget(self.table)

        detail = QWidget()
        d_lay = QVBoxLayout(detail)
        d_lay.setContentsMargins(12, 0, 0, 0)
        self.lbl_selected = QLabel("폴더를 선택하세요.")
        self.lbl_selected.setStyleSheet("font-weight:700;font-size:14px;")
        self.caption_edit = QPlainTextEdit()
        self.caption_edit.setPlaceholderText("캡션 미리보기 / 직접 수정 (비우면 .txt 또는 AI 자동 생성)")
        self.caption_edit.textChanged.connect(self._update_counter)
        self.lbl_counter = QLabel("0 / 2200자 · 해시태그 0 / 30")
        self.lbl_counter.setStyleSheet("color:#64748b;font-size:12px;")

        btns = QHBoxLayout()
        btn_dry = QPushButton("  드라이런 미리보기")
        btn_dry.setObjectName("SecondaryBtn")
        btn_dry.setIcon(svg_icon("search", "#334155", 18))
        btn_dry.setIconSize(QSize(18, 18))
        btn_dry.clicked.connect(lambda: self._emit_action(dry_run=True))
        btn_pub = QPushButton("  선택 폴더 지금 업로드")
        btn_pub.setObjectName("PrimaryBtn")
        btn_pub.setIcon(svg_icon("send", "#ffffff", 18))
        btn_pub.setIconSize(QSize(18, 18))
        btn_pub.clicked.connect(lambda: self._emit_action(dry_run=False))
        btns.addWidget(btn_dry)
        btns.addWidget(btn_pub)

        d_lay.addWidget(self.lbl_selected)
        d_lay.addWidget(self.caption_edit, 1)
        d_lay.addWidget(self.lbl_counter)
        d_lay.addLayout(btns)
        splitter.addWidget(detail)
        splitter.setSizes([640, 360])
        root.addWidget(splitter, 1)

        self.refresh()

    def refresh(self) -> None:
        self._jobs = self.ctx.job_repo.list_jobs(limit=200)
        self.table.setRowCount(len(self._jobs))
        for row, job in enumerate(self._jobs):
            vals = [
                job.get("current_name", ""),
                job.get("status", ""),
                job.get("media_type", ""),
                job.get("caption_source") or "-",
                job.get("template_source") or "-",
                job.get("last_error_message") or "",
            ]
            for col, val in enumerate(vals):
                self.table.setItem(row, col, QTableWidgetItem(str(val)))

    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if idx >= len(self._jobs):
            return
        job = self._jobs[idx]
        self.lbl_selected.setText(f"{job.get('current_name')} ({job.get('status')})")
        self.caption_edit.setPlainText(job.get("caption_text") or "")

    def _update_counter(self) -> None:
        text = self.caption_edit.toPlainText()
        tags = len(extract_hashtags(text))
        self.lbl_counter.setText(f"{len(text)} / 2200자 · 해시태그 {tags} / 30")

    def _emit_action(self, dry_run: bool) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        job = self._jobs[rows[0].row()]
        self.publish_folder_requested.emit(
            str(job["drive_folder_id"]),
            dry_run,
            self.caption_edit.toPlainText().strip(),
        )
