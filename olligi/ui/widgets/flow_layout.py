"""폭이 좁으면 다음 줄로 넘기는 가로 배치 (Qt FlowLayout 예제 이식) — 가로 스크롤 대신 줄바꿈."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget


class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, spacing: int = 8) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = area.x(), area.y(), 0
        gap = max(0, self.spacing())
        line: list[tuple[QLayoutItem, QRect]] = []

        def place_line() -> None:
            for it, r in line:  # 높이가 다른 버튼 · 글자를 같은 줄에서 세로 가운데로 맞춘다
                it.setGeometry(r.translated(0, (line_h - r.height()) // 2))
            line.clear()

        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            w = max(min(hint.width(), area.width()), item.minimumSize().width())
            if x > area.x() and x + w > area.right() + 1:
                place_line()
                x, y, line_h = area.x(), y + line_h + gap, 0
            if apply:
                line.append((item, QRect(QPoint(x, y), QSize(w, hint.height()))))
            x += w + gap
            line_h = max(line_h, hint.height())
        place_line()
        return y + line_h - rect.y() + m.bottom()
