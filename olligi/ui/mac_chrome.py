"""macOS Sonoma/Sequoia 스타일 팝업·드롭다운·팝업메뉴 전역 폴리셔."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QMenu,
    QMessageBox,
    QPushButton,
    QWizard,
)


def polish_combo_box(cb: QComboBox) -> None:
    """QComboBox 드롭다운 팝업을 둥근 반투명 macOS 팝오버로 다듬는다."""
    cb.setMaxVisibleItems(12)
    view = cb.view()
    if view is not None:
        view.setSpacing(2)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        popup = view.parentWidget()
        if popup is not None and popup is not cb:
            popup.setObjectName("MacComboPopup")
            flags = popup.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
            popup.setWindowFlags(flags)
            popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)


def polish_menu(menu: QMenu) -> None:
    """QMenu 팝업 메뉴에 프레임 없는 반투명 둥근 모서리를 적용한다 (시스템 트레이 메뉴 제외)."""
    if menu.property("_mac_chrome_skip"):
        return
    flags = menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
    menu.setWindowFlags(flags)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)


def polish_message_box(box: QMessageBox) -> None:
    """QMessageBox 기본 버튼을 앱의 macOS 스타일 Primary/Secondary/Danger 버튼으로 매핑한다."""
    primary_roles = (
        QMessageBox.ButtonRole.AcceptRole,
        QMessageBox.ButtonRole.YesRole,
        QMessageBox.ButtonRole.ApplyRole,
    )
    labels = {
        QMessageBox.StandardButton.Ok: "확인",
        QMessageBox.StandardButton.Cancel: "취소",
        QMessageBox.StandardButton.Yes: "예",
        QMessageBox.StandardButton.No: "아니요",
    }
    for btn in box.buttons():
        if not isinstance(btn, QPushButton):
            continue
        if (label := labels.get(box.standardButton(btn))) is not None:
            btn.setText(label)
        cur_name = btn.objectName()
        if cur_name and not cur_name.startswith(("__qt__", "qt_")):
            continue
        role = box.buttonRole(btn)
        if role in primary_roles:
            btn.setObjectName("PrimaryBtn")
        elif role == QMessageBox.ButtonRole.DestructiveRole:
            btn.setObjectName("DangerBtn")
        else:
            btn.setObjectName("SecondaryBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        st = btn.style()
        if st is not None:
            st.unpolish(btn)
            st.polish(btn)


def polish_wizard(wiz: QWizard) -> None:
    """QWizard를 ModernStyle로 맞추고 표준 네비게이션 버튼에 macOS 스타일을 적용한다."""
    wiz.setWizardStyle(QWizard.WizardStyle.ModernStyle)
    btn_map = [
        (QWizard.WizardButton.NextButton, "PrimaryBtn"),
        (QWizard.WizardButton.FinishButton, "PrimaryBtn"),
        (QWizard.WizardButton.CommitButton, "PrimaryBtn"),
        (QWizard.WizardButton.BackButton, "SecondaryBtn"),
        (QWizard.WizardButton.CancelButton, "SecondaryBtn"),
    ]
    for which, obj_name in btn_map:
        btn = wiz.button(which)
        if not isinstance(btn, QPushButton):
            continue
        cur_name = btn.objectName()
        if cur_name and not cur_name.startswith(("__qt__", "qt_")):
            continue
        btn.setObjectName(obj_name)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        st = btn.style()
        if st is not None:
            st.unpolish(btn)
            st.polish(btn)


class MacChromeEventFilter(QObject):
    """전역 Polish/Show 시점에 드롭다운·팝업·메뉴를 자동 폴리싱한다."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.Polish, QEvent.Type.Show):
            try:
                if isinstance(obj, QComboBox):
                    polish_combo_box(obj)
                elif isinstance(obj, QMenu):
                    polish_menu(obj)
                elif isinstance(obj, QMessageBox):
                    polish_message_box(obj)
                elif isinstance(obj, QWizard):
                    polish_wizard(obj)
            except Exception:
                pass
        return False


def install_mac_chrome(app: QApplication) -> MacChromeEventFilter:
    """Fusion 베이스 + 전역 macOS 팝업/드롭다운/메뉴 폴리셔를 1회 설치한다."""
    existing = app.property("_olligi_mac_chrome_filter")
    if app.property("_olligi_mac_chrome_installed") and isinstance(existing, MacChromeEventFilter):
        return existing
    app.setStyle("Fusion")
    filt = MacChromeEventFilter(app)
    app.installEventFilter(filt)
    app.setProperty("_olligi_mac_chrome_installed", True)
    app.setProperty("_olligi_mac_chrome_filter", filt)
    return filt
