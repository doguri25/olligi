"""올리기도우미 메인 윈도우 (지연 탭 생성 최적화, 버전/제작자 표기, 자동 업데이트)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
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
from olligi.core.updater import UpdateInfo, check_for_updates, utc_now_iso
from olligi.providers.base import UserActionRequiredError
from olligi.ui.icons import make_brand_pixmap, svg_icon, theme_icon_color
from olligi.ui.mac_chrome import install_mac_chrome
from olligi.ui.styles import get_stylesheet
from olligi.ui.tray import OlligiTray, make_app_icon
from olligi.ui.views.dashboard_view import DashboardView
from olligi.ui.widgets.account_picker import MacAccountPicker
from olligi.version import APP_AUTHOR_CREDIT, APP_NAME, APP_VERSION

if TYPE_CHECKING:
    from olligi.ui.views.compose_view import ComposeView
    from olligi.ui.views.logs_view import LogsView
    from olligi.ui.views.queue_view import QueueView
    from olligi.ui.views.settings_view import SettingsView
    from olligi.ui.views.template_studio_view import TemplateStudioView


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
            from olligi.core.models import CaptionRequest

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


class UpdateCheckWorker(QThread):
    checked = Signal(object, bool)  # UpdateInfo, manual
    failed = Signal(str, bool)  # error, manual

    def __init__(self, manual: bool = False) -> None:
        super().__init__()
        self.manual = manual

    def run(self) -> None:
        try:
            info = check_for_updates(current_version=APP_VERSION)
            self.checked.emit(info, self.manual)
        except Exception as exc:
            self.failed.emit(str(exc), self.manual)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        app_inst = QApplication.instance()
        if isinstance(app_inst, QApplication):
            install_mac_chrome(app_inst)
        self.ctx = ctx
        self._worker: PipelineWorker | None = None
        self._caption_worker: CaptionWorker | None = None
        self._update_worker: UpdateCheckWorker | None = None
        self._available_update: UpdateInfo | None = None
        self._force_quit = False

        # 지연 생성 뷰 백킹 필드
        self._compose_view: ComposeView | None = None
        self._queue_view: QueueView | None = None
        self._studio_view: TemplateStudioView | None = None
        self._logs_view: LogsView | None = None
        self._settings_view: SettingsView | None = None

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

        self.account_combo = MacAccountPicker(
            compact=False,
            show_add_action=True,
            theme=ctx.config.ui.theme,
        )
        self.account_combo.currentIndexChanged.connect(self._on_account_combo_changed)
        self.account_combo.add_account_requested.connect(self._open_account_connect)
        sb_lay.addWidget(self.account_combo)
        sb_lay.addSpacing(12)
        self._sync_account_combo()

        # 스택: 시작 시 대시보드만 즉시 생성, 나머지 5개는 플레이스홀더로 두고 최초 접근 시 생성
        self.stack = QStackedWidget()
        self.dashboard_view = DashboardView(ctx)
        self.stack.addWidget(self.dashboard_view)
        for _ in range(5):
            self.stack.addWidget(QWidget())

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

        # 새 버전 알림 버튼 (업데이트 발견 시 노출)
        self.btn_update_banner = QPushButton("  새 버전 업데이트")
        self.btn_update_banner.setObjectName("PrimaryBtn")
        self.btn_update_banner.setIconSize(QSize(18, 18))
        self.btn_update_banner.setVisible(False)
        self.btn_update_banner.clicked.connect(self._open_update_dialog)
        sb_lay.addWidget(self.btn_update_banner)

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

        # 버전 & 제작자 푸터 (항상 표시)
        footer = QFrame()
        footer.setObjectName("Card")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(12, 10, 12, 10)
        fl.setSpacing(2)
        self.lbl_footer_ver = QLabel(f"{APP_NAME} v{APP_VERSION}")
        self.lbl_footer_ver.setStyleSheet("font-size:13px;font-weight:700;")
        self.lbl_footer_author = QLabel(APP_AUTHOR_CREDIT)
        self.lbl_footer_author.setObjectName("MutedText")
        self.lbl_footer_author.setStyleSheet("font-size:12px;")
        self.lbl_footer_author.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fl.addWidget(self.lbl_footer_ver)
        fl.addWidget(self.lbl_footer_author)
        sb_lay.addWidget(footer)

        layout.addWidget(sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # 대시보드 시그널 연결
        self.dashboard_view.run_now_clicked.connect(lambda: self._run_slot(dry_run=False))
        self.dashboard_view.dry_run_clicked.connect(lambda: self._run_slot(dry_run=True))
        self.dashboard_view.open_wizard_clicked.connect(self._open_wizard)
        self.dashboard_view.refresh_token_clicked.connect(self._open_account_connect)
        self.dashboard_view.open_compose_clicked.connect(lambda: self._navigate_to(1))

        # 트레이
        self.tray = OlligiTray(self)
        self.tray.show_window_requested.connect(self._restore_window)
        self.tray.run_now_requested.connect(lambda: self._run_slot(dry_run=False))
        self.tray.toggle_pause_requested.connect(self._toggle_pause)
        self.tray.quit_requested.connect(self._quit_app)
        if OlligiTray.isSystemTrayAvailable():
            self.tray.show()

        self._refresh_nav_icons(ctx.config.ui.theme)

        # 비차단 자동 업데이트 확인 (앱 첫 화면이 뜬 뒤 3초 후 백그라운드 실행)
        if ctx.config.updates.auto_check_on_startup:
            QTimer.singleShot(3000, lambda: self.check_updates_async(manual=False))

    def _replace_stack_widget(self, index: int, widget: QWidget) -> None:
        old = self.stack.widget(index)
        self.stack.removeWidget(old)
        self.stack.insertWidget(index, widget)
        if old is not None:
            old.deleteLater()

    @property
    def compose_view(self) -> ComposeView:
        if self._compose_view is None:
            from olligi.ui.views.compose_view import ComposeView

            view = ComposeView(self.ctx)
            view.publish_direct_requested.connect(self._publish_direct)
            view.ai_caption_requested.connect(self._generate_caption_async)
            view.schedules_changed.connect(self._refresh_all)
            self._compose_view = view
            self._replace_stack_widget(1, view)
        return self._compose_view

    @property
    def queue_view(self) -> QueueView:
        if self._queue_view is None:
            from olligi.ui.views.queue_view import QueueView

            view = QueueView(self.ctx)
            view.scan_requested.connect(self._scan_queue)
            view.publish_folder_requested.connect(self._publish_specific)
            self._queue_view = view
            self._replace_stack_widget(2, view)
        return self._queue_view

    @property
    def studio_view(self) -> TemplateStudioView:
        if self._studio_view is None:
            from olligi.ui.views.template_studio_view import TemplateStudioView

            view = TemplateStudioView(self.ctx)
            self._studio_view = view
            self._replace_stack_widget(3, view)
        return self._studio_view

    @property
    def logs_view(self) -> LogsView:
        if self._logs_view is None:
            from olligi.ui.views.logs_view import LogsView

            view = LogsView(self.ctx)
            self._logs_view = view
            self._replace_stack_widget(4, view)
        return self._logs_view

    @property
    def settings_view(self) -> SettingsView:
        if self._settings_view is None:
            from olligi.ui.views.settings_view import SettingsView

            view = SettingsView(self.ctx)
            view.settings_saved.connect(self._refresh_all)
            view.theme_changed.connect(self._apply_theme)
            view.update_check_requested.connect(lambda: self.check_updates_async(manual=True))
            self._settings_view = view
            self._replace_stack_widget(5, view)
        return self._settings_view

    def _ensure_view_for_index(self, idx: int) -> None:
        if idx == 1:
            _ = self.compose_view
        elif idx == 2:
            _ = self.queue_view
        elif idx == 3:
            _ = self.studio_view
        elif idx == 4:
            _ = self.logs_view
        elif idx == 5:
            _ = self.settings_view

    def _navigate_to(self, idx: int) -> None:
        btn = self._nav_group.button(idx)
        if btn:
            btn.setChecked(True)
        self._switch_page(idx)

    def _switch_page(self, idx: int) -> None:
        self._ensure_view_for_index(idx)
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
        self.account_combo.set_theme(theme)
        self.btn_update_banner.setIcon(svg_icon("download", "#ffffff", size=18))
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
        self.dashboard_view.refresh_icons(theme)
        if self._compose_view is not None:
            self._compose_view.refresh_icons(theme)
        if self._settings_view is not None:
            self._settings_view.refresh_icons(theme)

    def _sync_account_combo(self) -> None:
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        active_id = self.ctx.get_active_account().id
        selected_idx = 0
        for idx, acc in enumerate(self.ctx.config.accounts):
            subtitle = acc.label or acc.page_name or "Instagram"
            self.account_combo.addItem(
                acc.display_label(),
                acc.id,
                username=acc.username,
                subtitle=subtitle,
            )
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
        from olligi.ui.wizard.account_connect_dialog import AccountConnectDialog

        dlg = AccountConnectDialog(self.ctx, parent=self)
        if dlg.exec():
            self._refresh_all()

    def _refresh_all(self) -> None:
        self._sync_account_combo()
        self.dashboard_view.refresh()
        if self._compose_view is not None:
            self._compose_view.refresh()
        if self._queue_view is not None:
            self._queue_view.refresh()
        if self._logs_view is not None:
            self._logs_view.refresh()
        if self._settings_view is not None:
            self._settings_view.refresh_accounts()
        paused = self.ctx.scheduler.paused or not self.ctx.config.schedule.enabled
        self.lbl_sched_pill.setText("● 예약 일시정지" if paused else "● 예약 감시 중")
        self.lbl_sched_pill.setObjectName("BadgeWarn" if paused else "BadgeOk")
        self.lbl_sched_pill.style().unpolish(self.lbl_sched_pill)
        self.lbl_sched_pill.style().polish(self.lbl_sched_pill)

    def check_updates_async(self, manual: bool = False) -> None:
        if self._update_worker and self._update_worker.isRunning():
            return
        self._update_worker = UpdateCheckWorker(manual=manual)
        self._update_worker.checked.connect(self._on_update_checked)
        self._update_worker.failed.connect(self._on_update_failed)
        self._update_worker.start()

    def _on_update_checked(self, info: UpdateInfo, manual: bool) -> None:
        self.ctx.config.updates.last_checked_at = utc_now_iso()
        self.ctx.save_config()
        if self._settings_view is not None:
            self._settings_view.refresh_update_status()

        skipped = self.ctx.config.updates.skipped_version
        if info.has_update and (manual or info.latest_version != skipped):
            self._available_update = info
            self.btn_update_banner.setText(f"  새 버전 v{info.latest_version} 업데이트")
            self.btn_update_banner.setVisible(True)
            if manual:
                self._open_update_dialog()
            else:
                self.tray.notify(APP_NAME, f"새 버전 v{info.latest_version}을 사용할 수 있습니다.")
        elif manual:
            QMessageBox.information(
                self,
                "최신 버전",
                f"현재 최신 버전(v{APP_VERSION})을 사용 중입니다.",
            )

    def _on_update_failed(self, err: str, manual: bool) -> None:
        if manual:
            QMessageBox.warning(self, "업데이트 확인 실패", f"업데이트 서버에 연결하지 못했습니다.\n{err}")

    def _open_update_dialog(self) -> None:
        if not self._available_update:
            return
        from olligi.ui.wizard.update_dialog import UpdateDialog

        dlg = UpdateDialog(self._available_update, parent=self)

        def _on_skip(ver: str) -> None:
            self.ctx.config.updates.skipped_version = ver
            self.ctx.save_config()
            self.btn_update_banner.setVisible(False)

        dlg.version_skipped.connect(_on_skip)
        dlg.exec()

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
        from olligi.ui.wizard.setup_wizard import open_setup_wizard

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
