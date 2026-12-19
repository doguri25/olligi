"""올리기도우미 메인 윈도우 (사이드바 네비게이션 + 백그라운드 워커 + 트레이)."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.providers.base import UserActionRequiredError
from olligi.ui.tray import OlligiTray, make_app_icon
from olligi.ui.views.dashboard_view import DashboardView
from olligi.ui.views.logs_view import LogsView
from olligi.ui.views.queue_view import QueueView
from olligi.ui.views.settings_view import SettingsView
from olligi.ui.views.template_studio_view import TemplateStudioView
from olligi.ui.wizard.setup_wizard import open_setup_wizard
from olligi.version import APP_NAME, APP_VERSION


class PipelineWorker(QThread):
    finished_ok = Signal(str)
    failed = Signal(str, bool)  # message, is_user_action

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            msg = self._fn()
            self.finished_ok.emit(msg or "작업이 완료되었습니다.")
        except UserActionRequiredError as exc:
            self.failed.emit(str(exc), True)
        except Exception as exc:
            self.failed.emit(str(exc), False)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._worker: PipelineWorker | None = None
        self._force_quit = False

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(make_app_icon(128))
        self.resize(1120, 720)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 사이드바
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(16, 20, 16, 16)
        sb_lay.setSpacing(6)

        brand = QLabel(APP_NAME)
        brand.setObjectName("BrandTitle")
        sub = QLabel(f"@{ctx.config.instagram.target_username} · v{APP_VERSION}")
        sub.setObjectName("BrandSub")
        sb_lay.addWidget(brand)
        sb_lay.addWidget(sub)
        sb_lay.addSpacing(14)

        self.stack = QStackedWidget()
        self.dashboard_view = DashboardView(ctx)
        self.queue_view = QueueView(ctx)
        self.studio_view = TemplateStudioView(ctx)
        self.logs_view = LogsView(ctx)
        self.settings_view = SettingsView(ctx)

        for v in (
            self.dashboard_view,
            self.queue_view,
            self.studio_view,
            self.logs_view,
            self.settings_view,
        ):
            self.stack.addWidget(v)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        nav_items = [
            ("대시보드", 0),
            ("대기열 · 미리보기", 1),
            ("템플릿 스튜디오", 2),
            ("실행 로그", 3),
            ("설정", 4),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_page(i))
            self._nav_group.addButton(btn, idx)
            sb_lay.addWidget(btn)
        sb_lay.addStretch()

        layout.addWidget(sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # 시그널 연결
        self.dashboard_view.run_now_clicked.connect(lambda: self._run_slot(dry_run=False))
        self.dashboard_view.dry_run_clicked.connect(lambda: self._run_slot(dry_run=True))
        self.dashboard_view.open_wizard_clicked.connect(self._open_wizard)
        self.dashboard_view.refresh_token_clicked.connect(self._open_meta_refresh)
        self.queue_view.scan_requested.connect(self._scan_queue)
        self.queue_view.publish_folder_requested.connect(self._publish_specific)
        self.settings_view.settings_saved.connect(self._refresh_all)

        # 트레이
        self.tray = OlligiTray(self)
        self.tray.show_window_requested.connect(self._restore_window)
        self.tray.run_now_requested.connect(lambda: self._run_slot(dry_run=False))
        self.tray.toggle_pause_requested.connect(self._toggle_pause)
        self.tray.quit_requested.connect(self._quit_app)
        if OlligiTray.isSystemTrayAvailable():
            self.tray.show()

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self._refresh_all()

    def _refresh_all(self) -> None:
        self.dashboard_view.refresh()
        self.queue_view.refresh()
        self.logs_view.refresh()

    def _run_async(self, fn) -> None:
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, APP_NAME, "이미 다른 작업이 진행 중입니다.")
            return
        self._worker = PipelineWorker(fn)
        self._worker.finished_ok.connect(self._on_worker_ok)
        self._worker.failed.connect(self._on_worker_fail)
        self._worker.start()

    def _on_worker_ok(self, msg: str) -> None:
        self._refresh_all()
        if self.ctx.config.notifications.os_notify_on_success:
            self.tray.notify(APP_NAME, msg)

    def _on_worker_fail(self, msg: str, is_user_action: bool) -> None:
        self._refresh_all()
        if self.ctx.config.notifications.os_notify_on_failure:
            self.tray.notify(f"{APP_NAME} 확인 필요", msg, error=True)
        if is_user_action:
            QMessageBox.warning(self, "사용자 인증 필요", msg)
        else:
            QMessageBox.warning(self, "실행 오류", msg)

    def _scan_queue(self) -> None:
        def task() -> str:
            pending = self.ctx.build_pipeline().scan_queue()
            return f"대기 폴더 {len(pending)}건을 확인했습니다."

        self._run_async(task)

    def _run_slot(self, dry_run: bool) -> None:
        def task() -> str:
            reports = self.ctx.build_pipeline().run_scheduled_slot(slot_label="manual", dry_run=dry_run)
            if not reports:
                return "처리할 대기 폴더가 없습니다."
            return " / ".join(r.message for r in reports)

        self._run_async(task)

    def _publish_specific(self, folder_id: str, dry_run: bool, caption_override: str) -> None:
        def task() -> str:
            pipeline = self.ctx.build_pipeline()
            pending = pipeline.scan_queue()
            target = next((f for f in pending if f.id == folder_id), None)
            if not target:
                return "선택한 폴더가 대기열에 없거나 이미 처리되었습니다."
            rep = pipeline.process_folder(
                target,
                dry_run=dry_run,
                caption_override=caption_override or None,
            )
            return rep.message

        self._run_async(task)

    def _open_wizard(self) -> None:
        if open_setup_wizard(self.ctx, parent=self):
            self._refresh_all()

    def _open_meta_refresh(self) -> None:
        try:
            self.ctx.meta_setup.open_graph_explorer()
        except Exception as exc:
            QMessageBox.warning(self, "Chrome 실행 오류", str(exc))

    def _toggle_pause(self) -> None:
        new_paused = not self.ctx.scheduler.paused
        self.ctx.scheduler.set_paused(new_paused)
        self.tray.set_paused_state(new_paused)
        self.dashboard_view.refresh()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._force_quit = True
        self.ctx.scheduler.stop()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self.ctx.config.ui.minimize_to_tray_on_close and OlligiTray.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            self.tray.notify(APP_NAME, "백그라운드(트레이)에서 예약 업로드를 계속 감시합니다.")
            return
        self.ctx.scheduler.stop()
        super().closeEvent(event)
