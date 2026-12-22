"""여러 화면이 함께 쓰는 스크롤 · 폼 정렬 · 표 선택 유지 · 시각 표시 헬퍼."""

from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QFrame, QScrollArea, QTableWidget, QWidget


def scrollable(page: QWidget) -> QScrollArea:
    """탭 내용이 창보다 길어도 눌려 잘리지 않도록 세로 스크롤 영역으로 감싼다."""
    center_form_labels(page)
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setWidget(page)
    page.ensurePolished()
    sa.setMinimumWidth(page.minimumSizeHint().width() + sa.verticalScrollBar().sizeHint().width())
    return sa


def center_form_labels(root: QWidget) -> None:
    """QFormLayout은 라벨 높이를 글자 높이의 7/4까지만 늘려 높은 입력칸 옆에서 위로 치우친다. 최소 높이로 맞춘다."""
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            if item is not None and item.widget() is not None:
                item.widget().setMinimumHeight(26)


def reselect_row(table: QTableWidget, row: int | None) -> None:
    """목록을 다시 채운 뒤 선택을 옮긴다. 순서가 바뀌어도 다른 항목이 선택된 채 남지 않게 한다 (시그널 없음)."""
    table.blockSignals(True)
    table.clearSelection()
    if row is not None:
        table.selectRow(row)
    table.blockSignals(False)


def local_time(iso_utc: str, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """UTC로 저장된 ISO 시각을 이 PC의 시간대로 표시한다."""
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
    except ValueError:
        return iso_utc
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone().strftime(fmt)
