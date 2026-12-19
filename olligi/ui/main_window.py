"""올리기도우미 메인 윈도우 (모던 사이드바, 6개 뷰, 라이트/다크 전환, 백그라운드 워커)."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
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
from olligi.core.models import CaptionRequest
from olligi.providers.base import UserActionRequiredError
from olligi.ui.icons import make_brand_pixmap, svg_icon, theme_icon_color
from olligi.ui.styles import get_stylesheet
from olligi.ui.tray import OlligiTray, make_app_icon
from olligi.ui.views.compose_view import ComposeView
from olligi.ui.views.dashboard_view import DashboardView
from olligi.ui.views.logs_view import LogsView
from olligi.ui.views.queue_view import QueueView
from olligi.ui.views.settings_view import SettingsView
from olligi.ui.views.template_studio_view import TemplateStudioView
from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog
from olligi.ui.wizard.setup_wizard import open_setup_wizard
from olligi.version import APP_NAME, APP_VERSION


class PipelineWorker(QThread):
    finished_ok = Signal(str)
    failed = Signal(str, bool)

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


class CaptionWorker(QThread):
    generated = Signal(str)
    failed = Signal(str, bool)

    def __init__(self, ctx: AppContext, title: str, images: list) -> None:
        super().__init__()
        self.ctx = ctx
        self.title = title
        self.images = images

    def run(self) -> None:
        try:
            ai = self.ctx.build_ai_orchestrator()
            res = ai.generate_caption(
                CaptionRequest(
                    folder_name=self.title,
                    image_paths=self.images,
                    language=self.ctx.config.ai.language,
                    tone_prompt=self.ctx.config.ai.brand_tone,
                    fixed_hashtags=self.ctx.config.ai.fixed_hashtags,
                    footer_text=self.ctx.config.ai.footer_text,
                )
            )
            self.generated.emit(res.text)
        except UserActionRequiredError as exc:
            self.failed.emit(str(exc), True)
        except Exception as exc:
            self.failed.emit(str(exc), False)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._worker: PipelineWorker | None = None
        self._caption_worker: CaptionWorker | None = None
        self._force_quit = False

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(make_app_icon(128))
        self.resize(1320, 840)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 모던 사이드바
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(18, 22, 18, 18)
        sb_lay.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(12)
        badge = QLabel()
        badge.setFixedSize(46, 46)
        badge.setPixmap(make_brand_pixmap(46))
        b_text = QVBoxLayout()
        b_text.setSpacing(2)
        brand = QLabel(APP_NAME)
        brand.setObjectName("BrandTitle")
        sub = QLabel(f"Studio · v{APP_VERSION}")
        sub.setObjectName("BrandSub")
        b_text.addWidget(brand)
        b_text.addWidget(sub)
        brand_row.addWidget(badge)
        brand_row.addLayout(b_text)
        brand_row.addStretch()
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(10)

        acc_row = QHBoxLayout()
        acc_row.setSpacing(8)
        self.account_combo = QComboBox()
        self.account_combo.currentIndexChanged.connect(self._on_account_combo_changed)
        self.btn_add_acc = QPushButton()
        self.btn_add_acc.setObjectName("ChipBtn")
        self.btn_add_acc.setFixedSize(42, 42)
        self.btn_add_acc.setIconSize(QSize(20, 20))
        self.btn_add_acc.setToolTip("간편 계정 추가 (1-클릭 로그인 / 토큰 붙여넣기)")
        self.btn_add_acc.clicked.connect(self._open_account_connect)
        acc_row.addWidget(self.account_combo, 1)
        acc_row.addWidget(self.btn_add_acc)
        sb_lay.addLayout(acc_row)
        sb_lay.addSpacing(12)
        self._sync_account_combo()

        self.stack = QStackedWidget()
        self.dashboard_view = DashboardView(ctx)
        self.compose_view = ComposeView(ctx)
        self.queue_view = QueueView(ctx)
        self.studio_view = TemplateStudioView(ctx)
        self.logs_view = LogsView(ctx)
        self.settings_view = SettingsView(ctx)

        for v in (
            self.dashboard_view,
            self.compose_view,
            self.queue_view,
            self.studio_view,
            self.logs_view,
            self.settings_view,
        ):
            self.stack.addWidget(v)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_meta: list[tuple[QPushButton, str, int]] = []
        nav_items = [
            ("대시보드", "dashboard", 0),
            ("직접 작성 · 예약", "compose", 1),
            ("드라이브 대기열", "drive_queue", 2),
            ("템플릿 스튜디오", "studio", 3),
            ("실행 로그", "logs", 4),
            ("설정", "settings", 5),
        ]
        for label, icon_name, idx in nav_items:
            btn = QPushButton(f"  {label}")
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setIconSize(QSize(21, 21))
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_page(i))
            self._nav_group.addButton(btn, idx)
            self._nav_meta.append((btn, icon_name, idx))
            sb_lay.addWidget(btn)

        sb_lay.addStretch()

        # 하단 상태 & 테마 토글
        self.lbl_sched_pill = QLabel("● 예약 감시 중")
        self.lbl_sched_pill.setObjectName("BadgeOk")
        self.lbl_sched_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_lay.addWidget(self.lbl_sched_pill)

        self.btn_theme = QPushButton("  다크 모드" if ctx.config.ui.theme == "light" else "  라이트 모드")
        self.btn_theme.setObjectName("SecondaryBtn")
        self.btn_theme.setIconSize(QSize(19, 19))
        self.btn_theme.clicked.connect(self._toggle_theme)
        sb_lay.addWidget(self.btn_theme)

        layout.addWidget(sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # 시그널 연결
        self.dashboard_view.run_now_clicked.connect(lambda: self._run_slot(dry_run=False))
        self.dashboard_view.dry_run_clicked.connect(lambda: self._run_slot(dry_run=True))
        self.dashboard_view.open_wizard_clicked.connect(self._open_wizard)
        self.dashboard_view.refresh_token_clicked.connect(self._open_account_connect)
        self.dashboard_view.open_compose_clicked.connect(lambda: self._navigate_to(1))

        self.compose_view.publish_direct_requested.connect(self._publish_direct)
        self.compose_view.ai_caption_requested.connect(self._generate_caption_async)
        self.compose_view.schedules_changed.connect(self._refresh_all)

        self.queue_view.scan_requested.connect(self._scan_queue)
        self.queue_view.publish_folder_requested.connect(self._publish_specific)
        self.settings_view.settings_saved.connect(self._refresh_all)
        self.settings_view.theme_changed.connect(self._apply_theme)

        # 트레이
        self.tray = OlligiTray(self)
        self.tray.show_window_requested.connect(self._restore_window)
        self.tray.run_now_requested.connect(lambda: self._run_slot(dry_run=False))
        self.tray.toggle_pause_requested.connect(self._toggle_pause)
        self.tray.quit_requested.connect(self._quit_app)
        if OlligiTray.isSystemTrayAvailable():
            self.tray.show()

        self._apply_theme(ctx.config.ui.theme)

    def _navigate_to(self, idx: int) -> None:
        btn = self._nav_group.button(idx)
        if btn:
            btn.setChecked(True)
        self._switch_page(idx)

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self._refresh_nav_icons(self.ctx.config.ui.theme)
        self._refresh_all()

    def _toggle_theme(self) -> None:
        next_theme = "dark" if self.ctx.config.ui.theme == "light" else "light"
        self.ctx.config.ui.theme = next_theme  # type: ignore[assignment]
        self.ctx.save_config()
        self._apply_theme(next_theme)

    def _refresh_nav_icons(self, theme: str) -> None:
        current = self.stack.currentIndex()
        for btn, icon_name, idx in self._nav_meta:
            role = "active" if idx == current else "default"
            btn.setIcon(svg_icon(icon_name, theme_icon_color(theme, role), size=21))
        self.btn_add_acc.setIcon(svg_icon("user_plus", theme_icon_color(theme, "accent"), size=20))
        if theme == "light":
            self.btn_theme.setIcon(svg_icon("moon", theme_icon_color(theme, "default"), size=19))
            self.btn_theme.setText("  다크 모드")
        else:
            self.btn_theme.setIcon(svg_icon("sun", "#fbbf24", size=19))
            self.btn_theme.setText("  라이트 모드")

    def _apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app:
            app.setStyleSheet(get_stylesheet(theme))
        self._refresh_nav_icons(theme)
        if hasattr(self.compose_view, "refresh_icons"):
            self.compose_view.refresh_icons(theme)
        if hasattr(self.dashboard_view, "refresh_icons"):
            self.dashboard_view.refresh_icons(theme)
        if hasattr(self.settings_view, "refresh_icons"):
            self.settings_view.refresh_icons(theme)

    def _sync_account_combo(self) -> None:
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        active_id = self.ctx.get_active_account().id
        selected_idx = 0
        for idx, acc in enumerate(self.ctx.config.accounts):
            self.account_combo.addItem(acc.display_label(), acc.id)
            if acc.id == active_id:
                selected_idx = idx
        self.account_combo.setCurrentIndex(selected_idx)
        self.account_combo.blockSignals(False)

    def _on_account_combo_changed(self, idx: int) -> None:
        acc_id = self.account_combo.itemData(idx)
        if not acc_id or acc_id == self.ctx.config.active_account_id:
            return
        self.ctx.set_active_account(str(acc_id))
        self._refresh_all()

    def _open_account_connect(self) -> None:
        dlg = AccountConnectDialog(self.ctx, parent=self)
        if dlg.exec():
            self._refresh_all()

    def _refresh_all(self) -> None:
        self._sync_account_combo()
        self.dashboard_view.refresh()
        self.compose_view.refresh()
        self.queue_view.refresh()
        self.logs_view.refresh()
        self.settings_view.refresh_accounts()
        paused = self.ctx.scheduler.paused or not self.ctx.config.schedule.enabled
        self.lbl_sched_pill.setText("● 예약 일시정지" if paused else "● 예약 감시 중")
        self.lbl_sched_pill.setObjectName("BadgeWarn" if paused else "BadgeOk")
        self.lbl_sched_pill.style().unpolish(self.lbl_sched_pill)
        self.lbl_sched_pill.style().polish(self.lbl_sched_pill)

    def _run_async(self, fn) -> None:
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, APP_NAME, "이미 다른 작업이 진행 중입니다.")
            return
        self._worker = PipelineWorker(fn)
        self._worker.finished_ok.connect(self._on_worker_ok)
        self._worker.failed.connect(self._on_worker_fail)
        self._worker.start()

    def _generate_caption_async(self, title: str, images: list) -> None:
        if self._caption_worker and self._caption_worker.isRunning():
            return
        self._caption_worker = CaptionWorker(self.ctx, title, images)
        self._caption_worker.generated.connect(self.compose_view.set_generated_caption)
        self._caption_worker.failed.connect(self._on_worker_fail)
        self._caption_worker.start()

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

    def _publish_direct(self, post_id: int, dry_run: bool) -> None:
        def task() -> str:
            rep = self.ctx.build_pipeline().publish_direct_post(post_id, dry_run=dry_run)
            return rep.message

        self._run_async(task)

    def _open_wizard(self) -> None:
        if open_setup_wizard(self.ctx, parent=self):
            self._refresh_all()

    def _open_meta_refresh(self) -> None:
        try:
            self.ctx.meta_setup.open_graph_explorer()
        except Exception as exc:
            QMessageBox.warning(self, "브라우저 실행 오류", str(exc))

    def _toggle_pause(self) -> None:
        new_paused = not self.ctx.scheduler.paused
        self.ctx.scheduler.set_paused(new_paused)
        self.tray.set_paused_state(new_paused)
        self._refresh_all()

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
