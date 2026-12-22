"""자동 업데이트 알림·릴리즈 노트·다운로드 진행률 다이얼로그."""

from __future__ import annotations

import webbrowser

from PySide6.QtCore import QSize, QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from olligi.core.updater import UpdateInfo, download_update_asset, format_bytes
from olligi.ui.icons import make_brand_pixmap, svg_icon
from olligi.version import APP_AUTHOR_CREDIT, APP_NAME


class UpdateDownloadWorker(QThread):
    """설치 파일만 받아 두고 경로를 알린다 (설치는 앱 종료 시 진행)."""

    progress = Signal(int, int)  # received, total
    finished_ok = Signal(str)  # installer path
    failed = Signal(str)

    def __init__(self, info: UpdateInfo) -> None:
        super().__init__()
        self.info = info
        self._cancelled = False

    def cancel(self) -> None:
        """앱 종료 시 다음 청크에서 다운로드를 멈춘다 (실행 중 QThread 파괴로 인한 강제 종료 방지)."""
        self._cancelled = True

    def _on_progress(self, received: int, total: int) -> None:
        if self._cancelled:
            raise RuntimeError("업데이트 다운로드가 취소되었습니다.")
        self.progress.emit(received, total)

    def run(self) -> None:
        try:
            path = download_update_asset(self.info, progress_cb=self._on_progress)
            self.finished_ok.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDialog(QDialog):
    """새 버전 안내, 릴리즈 노트 확인, 다운로드 후 앱 종료(또는 즉시 재시작) 시 자동 설치."""

    version_skipped = Signal(str)
    installer_ready = Signal(str)  # 받아 둔 설치 파일 경로
    restart_requested = Signal()

    def __init__(self, info: UpdateInfo, parent: QWidget | None = None, ready_path: str = "") -> None:
        super().__init__(parent)
        self.info = info
        self._ready_path = ready_path
        self._worker: UpdateDownloadWorker | None = None

        self.setWindowTitle(f"{APP_NAME} 업데이트")
        self.resize(620, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(14)
        logo = QLabel()
        logo.setFixedSize(48, 48)
        logo.setPixmap(make_brand_pixmap(48))
        h_text = QVBoxLayout()
        title = QLabel(f"새 버전 v{info.latest_version} 사용 가능")
        title.setObjectName("PageTitle")
        sub = QLabel(f"현재 v{info.current_version}  →  최신 v{info.latest_version}  ·  {APP_AUTHOR_CREDIT}")
        sub.setObjectName("MutedText")
        h_text.addWidget(title)
        h_text.addWidget(sub)
        head.addWidget(logo)
        head.addLayout(h_text, 1)
        root.addLayout(head)

        if info.asset_name:
            meta_card = QFrame()
            meta_card.setObjectName("Card")
            ml = QHBoxLayout(meta_card)
            ml.setContentsMargins(16, 12, 16, 12)
            lbl_file = QLabel(f"설치 파일: {info.asset_name}")
            lbl_file.setStyleSheet("font-weight:700;")
            lbl_size = QLabel(format_bytes(info.asset_size))
            lbl_size.setObjectName("BadgeInfo")
            ml.addWidget(lbl_file)
            ml.addStretch()
            ml.addWidget(lbl_size)
            root.addWidget(meta_card)

        lbl_notes = QLabel("업데이트 내역")
        lbl_notes.setObjectName("SectionTitle")
        root.addWidget(lbl_notes)

        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlainText(info.release_notes or "릴리즈 노트가 없습니다.")
        root.addWidget(self.notes, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        root.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_skip = QPushButton("이 버전 건너뛰기")
        btn_skip.setObjectName("SecondaryBtn")
        btn_skip.clicked.connect(self._skip_version)
        btn_web = QPushButton("릴리즈 페이지")
        btn_web.setObjectName("SecondaryBtn")
        btn_web.setIcon(svg_icon("browser", "#6366f1", 17))
        btn_web.setIconSize(QSize(17, 17))
        btn_web.clicked.connect(lambda: webbrowser.open(info.release_url))
        self.btn_download = QPushButton(
            "  지금 재시작하여 설치" if ready_path else "  다운로드 (앱 종료 시 자동 설치)"
        )
        self.btn_download.setObjectName("PrimaryBtn")
        self.btn_download.setIcon(svg_icon("download", "#ffffff", 18))
        self.btn_download.setIconSize(QSize(18, 18))
        self.btn_download.setEnabled(bool(ready_path or info.download_url))
        if ready_path:
            self.lbl_status.setText("설치 파일이 준비되어 있습니다 · 앱을 종료하면 자동으로 설치됩니다.")
        self.btn_download.clicked.connect(self._start_download)

        btn_row.addWidget(btn_skip)
        btn_row.addWidget(btn_web)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_download)
        root.addLayout(btn_row)

    def _skip_version(self) -> None:
        self.version_skipped.emit(self.info.latest_version)
        self.reject()

    def _start_download(self) -> None:
        if self._ready_path:
            self.restart_requested.emit()
            self.accept()
            return
        if self._worker and self._worker.isRunning():
            return
        self.btn_download.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.lbl_status.setText("업데이트 파일을 다운로드하는 중입니다…")
        self._worker = UpdateDownloadWorker(self.info)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, received: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(received * 100 / total))
            self.progress_bar.setValue(pct)
            self.lbl_status.setText(f"다운로드 중… {format_bytes(received)} / {format_bytes(total)} ({pct}%)")
        else:
            self.lbl_status.setText(f"다운로드 중… {format_bytes(received)}")

    def _on_done(self, path: str) -> None:
        self.progress_bar.setValue(100)
        self._ready_path = path
        self.installer_ready.emit(path)
        self.lbl_status.setText("다운로드 완료 · 앱을 종료하면 자동으로 설치됩니다.")
        box = QMessageBox(self)
        box.setWindowTitle("업데이트 준비 완료")
        box.setText(
            f"v{self.info.latest_version} 설치 파일을 받았습니다.\n"
            "지금 재시작하면 바로 설치 후 새 버전이 열리고, '나중에'를 누르면 앱을 종료할 때 자동으로 설치됩니다."
        )
        btn_now = box.addButton("지금 재시작하여 설치", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에 (종료 시 설치)", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is btn_now:
            self.restart_requested.emit()
        self.accept()

    def _on_failed(self, err: str) -> None:
        self.btn_download.setEnabled(True)
        self.lbl_status.setText(f"다운로드 실패: {err}")
        QMessageBox.warning(self, "업데이트 실패", err)
