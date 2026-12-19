"""macOS NSPopUpButton 감성의 인스타그램 계정 선택 위젯."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from olligi.ui.icons import (
    make_avatar_icon,
    make_avatar_pixmap,
    svg_icon,
    svg_pixmap,
    theme_icon_color,
)
from olligi.ui.mac_chrome import polish_menu


@dataclass
class _AccountEntry:
    label: str
    data: Any
    username: str
    subtitle: str


class MacAccountPicker(QPushButton):
    """원형 그라데이션 아바타 + @username + 상하 더블 쉐브론 + macOS 팝오버 메뉴.

    기존 QComboBox 호출부/테스트와 호환되는 API를 제공한다.
    """

    currentIndexChanged = Signal(int)
    add_account_requested = Signal()

    def __init__(
        self,
        compact: bool = False,
        show_add_action: bool = True,
        theme: str = "light",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._compact = compact
        self._show_add_action = show_add_action
        self._theme = theme
        self._items: list[_AccountEntry] = []
        self._current_index = -1
        self._signals_blocked = False

        self.setObjectName("MacAccountPicker")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(42 if compact else 56)
        if compact:
            self.setMinimumWidth(190)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 8, 5)
        lay.setSpacing(10 if not compact else 8)

        av_size = 24 if compact else 32
        self._avatar_size = av_size
        self.lbl_avatar = QLabel()
        self.lbl_avatar.setFixedSize(av_size, av_size)
        self.lbl_avatar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        text_box.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = QLabel("계정 선택")
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.lbl_title.setStyleSheet(
            f"font-size:{14 if compact else 14.5}px;font-weight:700;background:transparent;"
        )
        text_box.addWidget(self.lbl_title)

        self.lbl_sub: QLabel | None = None
        if not compact:
            self.lbl_sub = QLabel("Instagram")
            self.lbl_sub.setObjectName("MutedText")
            self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.lbl_sub.setStyleSheet("font-size:12px;background:transparent;")
            text_box.addWidget(self.lbl_sub)

        self.chevron_pill = QLabel()
        self.chevron_pill.setObjectName("MacChevronPill")
        self.chevron_pill.setFixedSize(24, 24)
        self.chevron_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chevron_pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        lay.addWidget(self.lbl_avatar)
        lay.addLayout(text_box, 1)
        lay.addWidget(self.chevron_pill)

        self.clicked.connect(self._open_menu)
        self.set_theme(theme)

    def blockSignals(self, block: bool) -> bool:  # noqa: N802
        prev = self._signals_blocked
        self._signals_blocked = block
        return prev

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        col = theme_icon_color(theme, "accent")
        self.chevron_pill.setPixmap(svg_pixmap("chevron_up_down", col, 15))

    def clear(self) -> None:
        self._items.clear()
        self._current_index = -1
        self._render_current()

    def addItem(  # noqa: N802
        self,
        label: str,
        userData: Any = None,  # noqa: N803
        username: str = "",
        subtitle: str = "",
    ) -> None:
        clean_user = username.lstrip("@") or label.split()[0].lstrip("@")
        entry = _AccountEntry(
            label=label,
            data=userData,
            username=clean_user,
            subtitle=subtitle or "Instagram",
        )
        self._items.append(entry)
        if self._current_index < 0:
            self._current_index = 0
            self._render_current()

    def count(self) -> int:
        return len(self._items)

    def currentIndex(self) -> int:  # noqa: N802
        return self._current_index

    def currentData(self) -> Any:  # noqa: N802
        if 0 <= self._current_index < len(self._items):
            return self._items[self._current_index].data
        return None

    def findData(self, data: Any) -> int:  # noqa: N802
        for idx, item in enumerate(self._items):
            if item.data == data:
                return idx
        return -1

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if not (0 <= index < len(self._items)):
            return
        changed = index != self._current_index
        self._current_index = index
        self._render_current()
        if changed and not self._signals_blocked:
            self.currentIndexChanged.emit(index)

    def _elide_text(self, text: str, max_chars: int = 18) -> str:
        if len(text) <= max_chars:
            return text
        return text[: max_chars - 1] + "…"

    def _render_current(self) -> None:
        if 0 <= self._current_index < len(self._items):
            entry = self._items[self._current_index]
            self.lbl_avatar.setPixmap(make_avatar_pixmap(entry.username, self._avatar_size))
            title_txt = f"@{entry.username}" if entry.username else entry.label
            self.lbl_title.setText(self._elide_text(title_txt, 17 if self._compact else 19))
            self.setToolTip(entry.label)
            if self.lbl_sub is not None:
                self.lbl_sub.setText(self._elide_text(entry.subtitle, 20))
        else:
            self.lbl_avatar.setPixmap(make_avatar_pixmap("O", self._avatar_size))
            self.lbl_title.setText("계정 없음")
            if self.lbl_sub is not None:
                self.lbl_sub.setText("계정을 추가해 주세요")

    def _open_menu(self) -> None:
        menu = QMenu(self)
        menu.setObjectName("MacAccountMenu")
        menu.setMinimumWidth(max(self.width(), 248))
        polish_menu(menu)

        for idx, entry in enumerate(self._items):
            is_cur = idx == self._current_index
            prefix = "✓  " if is_cur else "    "
            act = QAction(
                make_avatar_icon(entry.username, 22),
                f"{prefix}{entry.label}",
                menu,
            )
            act.triggered.connect(lambda _=False, i=idx: self.setCurrentIndex(i))
            menu.addAction(act)

        if self._show_add_action:
            if self._items:
                menu.addSeparator()
            act_add = QAction(
                svg_icon("user_plus", theme_icon_color(self._theme, "accent"), 18),
                "  새 인스타 · 메타 계정 추가…",
                menu,
            )
            act_add.triggered.connect(self.add_account_requested.emit)
            menu.addAction(act_add)

        pos = self.mapToGlobal(QPoint(0, self.height() + 6))
        menu.exec(pos)
