"""올리기도우미 (Olligi) 애플리케이션 엔트리포인트."""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import threading
from pathlib import Path

from olligi.core.config import get_logs_dir
from olligi.storage.secrets import RedactingLogFilter
from olligi.version import APP_NAME, APP_VERSION


def configure_logging() -> None:
    log_file = get_logs_dir() / "olligi.log"
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if root.handlers:
        return
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    filt = RedactingLogFilter()

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.addFilter(filt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.addFilter(filt)

    root.addHandler(fh)
    root.addHandler(sh)


def run_self_check() -> int:
    """GUI 없이 번들/환경 핵심 기능 자가 점검 (CI 및 패키징 스모크 테스트용)."""
    import os

    from PIL import Image

    from olligi.core.caption_rules import sanitize_and_validate_caption
    from olligi.core.config import AppConfig, TemplateConfig
    from olligi.core.models import ComposeMode, DriveFolder, JobStatus
    from olligi.core.state_machine import FolderStateMachine
    from olligi.imaging.composer import render_post_images
    from olligi.providers.ai_orchestrator import create_builtin_minimal_frame
    from olligi.storage.database import Database
    from olligi.storage.secrets import SecretStore, redact_text

    os.environ.setdefault("OLLIGI_INMEMORY_KEYRING", "1")
    with tempfile.TemporaryDirectory(prefix="olligi_check_") as tmp:
        td = Path(tmp)
        cfg = AppConfig()
        assert cfg.drive.queue_folder_name == "올리기도우미_대기열"
        assert cfg.schedule.times == ["12:00", "18:00", "21:00"]

        db = Database(td / "check.db")
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()

        secrets = SecretStore(use_memory=True)
        secrets.set("test", "AIza1234567890123456789012345")
        assert "***REDACTED" in redact_text(secrets.get("test") or "")

        sm = FolderStateMachine()
        f = DriveFolder(id="1", name="테스트_완료")
        assert sm.get_status(f) == JobStatus.COMPLETED

        cap = sanitize_and_validate_caption("안녕 **세상** " + " ".join(f"#t{i}" for i in range(40)))
        assert "**" not in cap and cap.count("#") <= 30

        sample = td / "sample.jpg"
        Image.new("RGB", (800, 1000), (60, 120, 200)).save(sample, format="JPEG")
        tpl = create_builtin_minimal_frame(1080, 1350, td / "tpl.png")
        for mode in (ComposeMode.MODE_1, ComposeMode.MODE_2, ComposeMode.MODE_3):
            out = render_post_images([sample], tpl, td / mode.value, "테스트 제목", TemplateConfig(compose_mode=mode))
            assert len(out) == 1 and out[0].rendered_path.exists()

    import PySide6.QtSvg  # noqa: F401
    import PySide6.QtWidgets  # noqa: F401
    from olligi.core.updater import is_newer_version
    from olligi.ui.icons import svg_pixmap  # noqa: F401

    assert is_newer_version("99.0.0", APP_VERSION)
    assert not is_newer_version(APP_VERSION, APP_VERSION)

    print(f"SELF_CHECK_OK {APP_NAME} v{APP_VERSION}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="olligi", description=f"{APP_NAME} 데스크톱 앱")
    parser.add_argument("--version", action="store_true", help="버전 출력 후 종료")
    parser.add_argument("--self-check", action="store_true", help="핵심 모듈 자가 점검 실행")
    args = parser.parse_args(argv)

    if args.version:
        print(f"{APP_NAME} v{APP_VERSION}")
        return 0
    if args.self_check:
        return run_self_check()

    configure_logging()

    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    from olligi.app_context import AppContext
    from olligi.ui.mac_chrome import install_mac_chrome
    from olligi.ui.main_window import MainWindow
    from olligi.ui.styles import get_stylesheet
    from olligi.ui.tray import make_app_icon

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_app_icon(128))
    install_mac_chrome(app)

    # 단일 인스턴스 락
    server_name = "com.doguri.olligi.single_instance"
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(200):
        sock.write(b"SHOW")
        sock.waitForBytesWritten(200)
        sock.disconnectFromServer()
        return 0
    QLocalServer.removeServer(server_name)
    single_server = QLocalServer()
    single_server.listen(server_name)

    ctx = AppContext()
    app.setStyleSheet(get_stylesheet(ctx.config.ui.theme))
    win = MainWindow(ctx)

    def _on_new_conn() -> None:
        conn = single_server.nextPendingConnection()
        if conn:
            conn.close()
        win._restore_window()

    from PySide6.QtCore import QTimer

    single_server.newConnection.connect(_on_new_conn)
    win.show()

    def _deferred_boot() -> None:
        ctx.recover_direct_posts()
        ctx.scheduler.start()
        ctx.sync_direct_schedules()
        win.dashboard_view.refresh()
        threading.Thread(target=ctx.check_tokens, name="token-check", daemon=True).start()

    QTimer.singleShot(50, _deferred_boot)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
