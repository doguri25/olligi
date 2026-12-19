"""커스텀 SVG 벡터 아이콘 렌더링, 이모지 0건, 대형 글자/버튼 스케일 검증 테스트."""

from __future__ import annotations

import os
import re
from pathlib import Path

from olligi.ui.icons import ICON_SVGS, make_brand_icon, make_brand_pixmap, svg_icon, svg_pixmap
from olligi.ui.styles import get_stylesheet

_EMOJI_RE = re.compile(
    r"[^\x00-\x7F\uAC00-\uD7A3\u3130-\u318F\u1100-\u11FF\s·•…✓→←↑↓▲▼●○─│┌┐└┘"
    r"\-—–‘’“”.,:;!?()\[\]{}/\\+=*#@%&^~`\"'|<>]"
)


def test_all_custom_svg_icons_render():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    assert app is not None

    assert len(ICON_SVGS) >= 26
    for name in ICON_SVGS:
        pix = svg_pixmap(name, color="#4f46e5", size=24)
        assert not pix.isNull(), f"{name} pixmap failed"
        assert pix.width() == 48 and pix.height() == 48
        ic = svg_icon(name, color="#ffffff", size=20)
        assert not ic.isNull(), f"{name} icon failed"

    bp = make_brand_pixmap(48)
    assert not bp.isNull()
    bi = make_brand_icon(64)
    assert not bi.isNull()


def test_zero_default_emojis_in_ui():
    ui_dir = Path(__file__).resolve().parents[2] / "olligi" / "ui"
    leftovers: list[str] = []
    for path in sorted(ui_dir.rglob("*.py")):
        if path.name == "icons.py":
            continue
        for ln, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found = _EMOJI_RE.findall(line)
            if found:
                leftovers.append(f"{path.relative_to(ui_dir)}:{ln} [{''.join(found)}]")
    assert leftovers == [], f"이모지가 남아 있습니다: {leftovers}"


def test_enlarged_typography_and_buttons():
    for theme in ("light", "dark"):
        css = get_stylesheet(theme)
        assert "font-size: 15px;" in css
        assert "font-size: 26px;" in css
        assert "font-size: 32px;" in css
        assert "min-height: 44px;" in css
        assert "min-height: 46px;" in css
        assert "min-width: 264px;" in css
        assert "#MacAccountPicker" in css
        assert "#MacAccountMenu" in css
        assert "QComboBox::down-arrow" in css
        assert "QComboBox QAbstractItemView::item" in css
        assert "QDialog, QMessageBox, QWizard" in css
        assert "QToolTip" in css
        assert "QCalendarWidget" in css
        assert "QCheckBox::indicator:checked" in css
        assert "QProgressBar::chunk" in css


def test_mac_account_picker_api_and_signals():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    from olligi.ui.widgets.account_picker import MacAccountPicker

    app = QApplication.instance() or QApplication([])
    assert app is not None

    picker = MacAccountPicker(compact=False, show_add_action=True, theme="light")
    changed: list[int] = []
    picker.currentIndexChanged.connect(changed.append)

    picker.addItem("@eueuruaa (기본)", "default", username="eueuruaa", subtitle="기본 계정")
    picker.addItem("@brand_two (서브)", "acc_2", username="brand_two", subtitle="서브 페이지")
    assert picker.count() == 2
    assert picker.currentData() == "default"
    assert picker.findData("acc_2") == 1
    assert "@eueuruaa" in picker.lbl_title.text()

    picker.setCurrentIndex(1)
    assert picker.currentData() == "acc_2"
    assert changed == [1]
    assert "@brand_two" in picker.lbl_title.text()

    picker.set_theme("dark")
    picker.clear()
    assert picker.count() == 0


def test_mac_chrome_event_filter_polishes_popups_and_combos():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QMessageBox, QWizard

    from olligi.ui.mac_chrome import (
        install_mac_chrome,
        polish_combo_box,
        polish_menu,
        polish_message_box,
        polish_wizard,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None

    f1 = install_mac_chrome(app)
    f2 = install_mac_chrome(app)
    assert f1 is f2

    cb = QComboBox()
    cb.addItems(["A", "B", "C"])
    polish_combo_box(cb)
    popup = cb.view().parentWidget()
    if popup is not None and popup is not cb:
        assert popup.objectName() == "MacComboPopup"
        assert popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    menu = QMenu()
    polish_menu(menu)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    tray_menu = QMenu()
    tray_menu.setProperty("_mac_chrome_skip", True)
    polish_menu(tray_menu)
    assert not tray_menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    box = QMessageBox()
    ok_btn = box.addButton(QMessageBox.StandardButton.Ok)
    cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
    polish_message_box(box)
    assert ok_btn.objectName() == "PrimaryBtn"
    assert cancel_btn.objectName() == "SecondaryBtn"

    wiz = QWizard()
    polish_wizard(wiz)
    assert wiz.wizardStyle() == QWizard.WizardStyle.ModernStyle
    assert wiz.button(QWizard.WizardButton.NextButton).objectName() == "PrimaryBtn"
    assert wiz.button(QWizard.WizardButton.FinishButton).objectName() == "PrimaryBtn"
    assert wiz.button(QWizard.WizardButton.BackButton).objectName() == "SecondaryBtn"
    assert wiz.button(QWizard.WizardButton.CancelButton).objectName() == "SecondaryBtn"

    cb.close()
    menu.close()
    tray_menu.close()
    box.close()
    wiz.close()
