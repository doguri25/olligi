"""토큰 · API 키 입력창 옆에 발급 페이지 바로가기 버튼을 붙이는 UI 헬퍼."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from olligi.core.links import open_link
from olligi.ui.icons import svg_icon, theme_icon_color


def make_link_button(label: str, url: str, theme: str = "light") -> QPushButton:
    """외부 발급 페이지로 이동하는 커스텀 SVG 아이콘 바로가기 버튼을 생성한다."""
    btn = QPushButton(f" {label}")
    btn.setObjectName("ChipBtn")
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setIcon(svg_icon("external_link", theme_icon_color(theme, "accent"), 15))
    btn.setIconSize(QSize(15, 15))
    btn.setToolTip(f"발급 페이지 열기: {url}")
    btn.setProperty("link_url", url)
    btn.clicked.connect(lambda _=False, u=url: open_link(u))
    return btn


def with_link_buttons(
    field: QWidget,
    buttons: list[tuple[str, str]],
    theme: str = "light",
) -> QWidget:
    """입력 위젯 오른쪽에 하나 이상의 바로가기 버튼을 가로로 배치한 컨테이너를 반환한다."""
    container = QWidget()
    lay = QHBoxLayout(container)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    lay.addWidget(field, 1)
    for label, url in buttons:
        lay.addWidget(make_link_button(label, url, theme=theme))
    return container
