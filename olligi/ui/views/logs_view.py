"""실행 로그 뷰 (필터 및 마스킹 내보내기)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.storage.secrets import redact_text
from olligi.ui.icons import set_themed_icon
from olligi.ui.widgets.view_helpers import local_time

_LEVELS = [("전체", "ALL"), ("정보", "INFO"), ("경고", "WARN"), ("오류", "ERROR")]


class LogsView(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("실행 로그")
        lbl.setObjectName("PageTitle")
        top.addWidget(lbl)
        top.addStretch()

        self.level_combo = QComboBox()
        for text, level in _LEVELS:
            self.level_combo.addItem(text, level)
        self.level_combo.currentIndexChanged.connect(self.refresh)
        btn_refresh = QPushButton("  새로고침")
        btn_refresh.setObjectName("SecondaryBtn")
        set_themed_icon(btn_refresh, "refresh", "accent", theme=ctx.config.ui.theme)
        btn_refresh.clicked.connect(self.refresh)
        btn_export = QPushButton("  로그 내보내기 (마스킹)")
        btn_export.setObjectName("SecondaryBtn")
        set_themed_icon(btn_export, "download", theme=ctx.config.ui.theme)
        btn_export.clicked.connect(self._export_logs)
        top.addWidget(self.level_combo)
        top.addWidget(btn_refresh)
        top.addWidget(btn_export)
        root.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels(["시각", "레벨", "단계", "실행기", "메시지"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.table, 1)
        self.refresh()

    def refresh(self) -> None:
        logs = self.ctx.log_repo.list_logs(level=self.level_combo.currentData(), limit=300)
        levels = {level: text for text, level in _LEVELS}
        self.table.setRowCount(len(logs))
        for r, entry in enumerate(logs):
            vals = [
                local_time(str(entry.get("created_at", ""))),
                levels.get(entry.get("level", ""), entry.get("level", "")),
                entry.get("stage", ""),
                entry.get("executor", ""),
                entry.get("message", ""),
            ]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setToolTip(v)
                self.table.setItem(r, c, cell)

    def _export_logs(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "로그 저장", "olligi_logs.txt", "Text (*.txt)")
        if not path:
            return
        logs = self.ctx.log_repo.list_logs(limit=1000)
        lines = [
            f"[{e['created_at']}] [{e['level']}] [{e['stage']}] [{e['executor']}] {e['message']}"
            for e in logs
        ]
        safe = redact_text("\n".join(lines))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(safe)
        QMessageBox.information(self, "완료", "민감정보가 마스킹된 로그를 저장했습니다.")
