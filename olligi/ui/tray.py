"""시스템 트레이 아이콘, 메뉴 및 OS 알림."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from olligi.ui.icons import make_brand_icon, svg_icon
from olligi.version import APP_NAME, APP_VERSION


def make_app_icon(size: int = 64) -> QIcon:
    return make_brand_icon(size=size)


class OlligiTray(QSystemTrayIcon):
    show_window_requested = Signal()
    run_now_requested = Signal()
    toggle_pause_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(make_app_icon(64), parent)
        self.setToolTip(f"{APP_NAME} v{APP_VERSION}")
        menu = QMenu(parent)
        menu.setProperty("_mac_chrome_skip", True)

        act_open = QAction(svg_icon("dashboard", "#334155", 16), f"{APP_NAME} 열기", menu)
        act_open.triggered.connect(self.show_window_requested.emit)
        menu.addAction(act_open)

        act_run = QAction(svg_icon("send", "#4f46e5", 16), "지금 1건 업로드 실행", menu)
        act_run.triggered.connect(self.run_now_requested.emit)
        menu.addAction(act_run)

        self.act_pause = QAction(svg_icon("clock", "#64748b", 16), "예약 일시정지", menu)
        self.act_pause.triggered.connect(self.toggle_pause_requested.emit)
        menu.addAction(self.act_pause)

        menu.addSeparator()
        act_quit = QAction("종료", menu)
        act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(act_quit)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window_requested.emit()

    def set_paused_state(self, paused: bool) -> None:
        self.act_pause.setText("예약 재개" if paused else "예약 일시정지")

    def notify(self, title: str, message: str, error: bool = False) -> None:
        if self.isSystemTrayAvailable():
            icon = (
                QSystemTrayIcon.MessageIcon.Warning
                if error
                else QSystemTrayIcon.MessageIcon.Information
            )
            self.showMessage(title, message, icon, 5000)
