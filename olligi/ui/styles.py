"""올리기도우미 (Olligi) 모던 스튜디오 Qt 스타일시트 (라이트 / 다크 테마, 대형 가독성 스케일)."""

from __future__ import annotations

import platform
import tempfile
from pathlib import Path

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget


def _ensure_control_svgs(theme: str) -> dict[str, str]:
    """QSS url()에 쓸 미니멀 SVG 인디케이터 파일을 임시 디렉터리에 준비한다 (QApplication 불필요)."""
    out_dir = Path(tempfile.gettempdir()) / "olligi_ui_svg"
    out_dir.mkdir(parents=True, exist_ok=True)
    accent = "#a5b4fc" if theme == "dark" else "#4f46e5"
    muted = "#cbd5e1" if theme == "dark" else "#475569"

    def _svg(color: str, body: str) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="2.4" '
            f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
        )

    specs = {
        "chevron_up_down": (
            f"chevron_up_down_{theme}.svg",
            _svg(accent, '<path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/>'),
        ),
        "chevron_up": (
            f"chevron_up_{theme}.svg",
            _svg(muted, '<path d="m6 15 6-6 6 6"/>'),
        ),
        "chevron_down": (
            f"chevron_down_{theme}.svg",
            _svg(muted, '<path d="m6 9 6 6 6-6"/>'),
        ),
        "check_white": (
            "check_white.svg",
            _svg("#ffffff", '<path d="m5 13 4 4L19 7"/>'),
        ),
    }
    paths: dict[str, str] = {}
    for key, (fname, content) in specs.items():
        path = out_dir / fname
        if not path.exists():
            path.write_text(content, encoding="utf-8")
        paths[key] = path.as_posix()
    return paths


def _os_font_family() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return '"Apple SD Gothic Neo"'
    if sys_name == "Windows":
        return '"Malgun Gothic"'
    return '"Noto Sans CJK KR"'


def _tokens(theme: str) -> dict[str, str]:
    if theme == "dark":
        return {
            "bg": "#0f1117",
            "surface": "#181b24",
            "surface_alt": "#1f2430",
            "sidebar": "#13161f",
            "border": "#2a3040",
            "border_strong": "#394156",
            "text": "#f1f5f9",
            "text_muted": "#94a3b8",
            "text_sub": "#cbd5e1",
            "nav_hover": "#202636",
            "nav_active_bg": "rgba(99, 102, 241, 0.24)",
            "nav_active_fg": "#c7d2fe",
            "hero_grad": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1e1b4b, stop:0.55 #312e81, stop:1 #4c1d95)",
            "hero_text": "#f8fafc",
            "hero_sub": "#c7d2fe",
            "table_head": "#1e2330",
            "table_alt": "#151922",
            "drop_bg": "#141824",
            "drop_border": "#475569",
            "insta_bg": "#141720",
            "ok_bg": "#064e3b",
            "ok_fg": "#6ee7b7",
            "info_bg": "#1e3a8a",
            "info_fg": "#93c5fd",
            "warn_bg": "#78350f",
            "warn_fg": "#fcd34d",
            "err_bg": "#7f1d1d",
            "err_fg": "#fca5a5",
            "chip_bg": "#232838",
            "chip_fg": "#e2e8f0",
            "chip_active_bg": "#6366f1",
            "chip_active_fg": "#ffffff",
            "scroll_handle": "#394156",
            "popover_bg": "rgba(26, 30, 42, 0.97)",
            "popover_border": "rgba(148, 163, 184, 0.24)",
            "control_pill": "rgba(99, 102, 241, 0.24)",
            "control_pill_hover": "rgba(99, 102, 241, 0.36)",
        }
    return {
        "bg": "#f4f5f9",
        "surface": "#ffffff",
        "surface_alt": "#f8fafc",
        "sidebar": "#ffffff",
        "border": "#e5e7ef",
        "border_strong": "#cbd5e1",
        "text": "#0f172a",
        "text_muted": "#64748b",
        "text_sub": "#334155",
        "nav_hover": "#f1f5f9",
        "nav_active_bg": "#eef2ff",
        "nav_active_fg": "#4338ca",
        "hero_grad": "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4f46e5, stop:0.55 #7c3aed, stop:1 #db2777)",
        "hero_text": "#ffffff",
        "hero_sub": "rgba(255, 255, 255, 0.90)",
        "table_head": "#f8fafc",
        "table_alt": "#fafbff",
        "drop_bg": "#f8f9ff",
        "drop_border": "#a5b4fc",
        "insta_bg": "#ffffff",
        "ok_bg": "#ecfdf5",
        "ok_fg": "#047857",
        "info_bg": "#eff6ff",
        "info_fg": "#1d4ed8",
        "warn_bg": "#fffbeb",
        "warn_fg": "#b45309",
        "err_bg": "#fef2f2",
        "err_fg": "#b91c1c",
        "chip_bg": "#f1f5f9",
        "chip_fg": "#334155",
        "chip_active_bg": "#4f46e5",
        "chip_active_fg": "#ffffff",
        "scroll_handle": "#cbd5e1",
        "popover_bg": "rgba(255, 255, 255, 0.97)",
        "popover_border": "rgba(15, 23, 42, 0.14)",
        "control_pill": "#eef2ff",
        "control_pill_hover": "#e0e7ff",
    }


def get_stylesheet(theme: str = "light") -> str:
    t = _tokens(theme)
    font_family = _os_font_family()
    svgs = _ensure_control_svgs(theme)
    return f"""
QWidget {{
    font-family: {font_family};
    font-size: 15px;
    color: {t["text"]};
}}
QMainWindow {{
    background-color: {t["bg"]};
}}

/* 사이드바 */
#Sidebar {{
    background-color: {t["sidebar"]};
    border-right: 1px solid {t["border"]};
    min-width: 264px;
    max-width: 264px;
}}
#BrandTitle {{
    font-size: 20px;
    font-weight: 800;
    color: {t["text"]};
    background: transparent;
}}
#BrandSub {{
    font-size: 12.5px;
    color: {t["text_muted"]};
    background: transparent;
}}
#AccountPill {{
    background-color: {t["surface_alt"]};
    border: 1px solid {t["border"]};
    border-radius: 12px;
    padding: 8px 12px;
    color: {t["text_sub"]};
    font-size: 14px;
    font-weight: 600;
}}
QPushButton#NavBtn {{
    text-align: left;
    padding: 0px 16px;
    min-height: 46px;
    border-radius: 12px;
    border: none;
    background: transparent;
    color: {t["text_sub"]};
    font-size: 15px;
    font-weight: 600;
}}
QPushButton#NavBtn:hover {{
    background-color: {t["nav_hover"]};
}}
QPushButton#NavBtn:checked {{
    background-color: {t["nav_active_bg"]};
    color: {t["nav_active_fg"]};
    font-weight: 700;
}}

/* 카드 & 히어로 */
QFrame#Card {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 18px;
}}
QFrame#HeroCard {{
    background: {t["hero_grad"]};
    border: none;
    border-radius: 22px;
}}
QLabel#HeroTitle {{
    color: {t["hero_text"]};
    font-size: 28px;
    font-weight: 800;
    background: transparent;
}}
QLabel#HeroSub {{
    color: {t["hero_sub"]};
    font-size: 15px;
    background: transparent;
}}
QLabel#PageTitle {{
    font-size: 26px;
    font-weight: 800;
    color: {t["text"]};
    background: transparent;
}}
QLabel#SectionTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {t["text"]};
    background: transparent;
}}
QLabel#MutedText {{
    font-size: 13.5px;
    color: {t["text_muted"]};
    background: transparent;
}}
QLabel#CardTitle {{
    font-size: 14px;
    color: {t["text_muted"]};
    font-weight: 600;
    background: transparent;
}}
QLabel#CardValue {{
    font-size: 32px;
    color: {t["text"]};
    font-weight: 800;
    background: transparent;
}}

/* 상태 필 배지 */
QLabel#BadgeOk {{
    background-color: {t["ok_bg"]};
    color: {t["ok_fg"]};
    border-radius: 12px;
    padding: 6px 13px;
    font-size: 13px;
    font-weight: 700;
}}
QLabel#BadgeInfo {{
    background-color: {t["info_bg"]};
    color: {t["info_fg"]};
    border-radius: 12px;
    padding: 6px 13px;
    font-size: 13px;
    font-weight: 700;
}}
QLabel#BadgeWarn {{
    background-color: {t["warn_bg"]};
    color: {t["warn_fg"]};
    border-radius: 12px;
    padding: 6px 13px;
    font-size: 13px;
    font-weight: 700;
}}
QLabel#BadgeErr {{
    background-color: {t["err_bg"]};
    color: {t["err_fg"]};
    border-radius: 12px;
    padding: 6px 13px;
    font-size: 13px;
    font-weight: 700;
}}

/* 버튼 (큼직한 터치/클릭 영역) */
QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4f46e5, stop:0.65 #7c3aed, stop:1 #ec4899);
    color: #ffffff;
    border: none;
    border-radius: 12px;
    padding: 0px 20px;
    min-height: 44px;
    font-size: 15px;
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4338ca, stop:0.65 #6d28d9, stop:1 #db2777);
}}
QPushButton#HeroBtn {{
    background-color: #ffffff;
    color: #4338ca;
    border: none;
    border-radius: 12px;
    padding: 0px 20px;
    min-height: 44px;
    font-size: 15px;
    font-weight: 700;
}}
QPushButton#HeroBtn:hover {{
    background-color: #eef2ff;
}}
QPushButton#HeroGhostBtn {{
    background-color: rgba(255, 255, 255, 0.20);
    color: #ffffff;
    border: none;
    border-radius: 12px;
    padding: 0px 18px;
    min-height: 44px;
    font-size: 15px;
    font-weight: 600;
}}
QPushButton#HeroGhostBtn:hover {{
    background-color: rgba(255, 255, 255, 0.30);
}}
QPushButton#SecondaryBtn {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 11px;
    padding: 0px 16px;
    min-height: 42px;
    font-size: 14.5px;
    font-weight: 600;
}}
QPushButton#SecondaryBtn:hover {{
    background-color: {t["surface_alt"]};
}}
QPushButton#DangerBtn {{
    background-color: {t["err_bg"]};
    color: {t["err_fg"]};
    border: 1.5px solid transparent;
    border-radius: 11px;
    padding: 0px 16px;
    min-height: 42px;
    font-size: 14.5px;
    font-weight: 600;
}}
QPushButton#ChipBtn, QPushButton#DayChip {{
    background-color: {t["chip_bg"]};
    color: {t["chip_fg"]};
    border: 1.5px solid {t["border"]};
    border-radius: 16px;
    padding: 0px 14px;
    min-height: 34px;
    font-size: 14px;
    font-weight: 600;
}}
QPushButton#ChipBtn:hover, QPushButton#DayChip:hover {{
    border-color: #6366f1;
}}
QPushButton#DayChip:checked {{
    background-color: {t["chip_active_bg"]};
    color: {t["chip_active_fg"]};
    border-color: {t["chip_active_bg"]};
}}
QPushButton#PrimaryBtn:disabled, QPushButton#SecondaryBtn:disabled, QPushButton#DangerBtn:disabled, QPushButton#ChipBtn:disabled {{
    background: {t["chip_bg"]};
    color: {t["text_muted"]};
    border-color: {t["border"]};
}}
QPushButton#PrimaryBtn:disabled {{
    background: {t["border_strong"]};
}}

/* 입력 폼 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 10px;
    padding: 0px 12px;
    min-height: 40px;
    font-size: 15px;
    selection-background-color: #6366f1;
    selection-color: #ffffff;
}}
QTextEdit, QPlainTextEdit {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 15px;
    selection-background-color: #6366f1;
    selection-color: #ffffff;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QDateEdit:focus, QDateTimeEdit:focus {{
    border: 2px solid #6366f1;
}}

/* macOS 스타일 드롭다운 (QComboBox) & 팝오버 리스트 */
QComboBox {{
    padding: 0px 40px 0px 14px;
    border-radius: 10px;
}}
QComboBox:hover {{
    background-color: {t["surface_alt"]};
    border-color: #818cf8;
}}
QComboBox:on {{
    border: 2px solid #6366f1;
}}
QComboBox::drop-down {{
    subcontrol-origin: border;
    subcontrol-position: center right;
    width: 26px;
    height: 26px;
    right: 7px;
    border: none;
    border-radius: 7px;
    background-color: {t["control_pill"]};
}}
QComboBox::drop-down:hover {{
    background-color: {t["control_pill_hover"]};
}}
QComboBox::down-arrow {{
    image: url("{svgs['chevron_up_down']}");
    width: 14px;
    height: 14px;
}}
QFrame#MacComboPopup {{
    background-color: transparent;
    border: none;
}}
QComboBox QAbstractItemView {{
    background-color: {t["popover_bg"]};
    color: {t["text"]};
    border: 1px solid {t["popover_border"]};
    border-radius: 13px;
    padding: 6px;
    font-size: 14.5px;
    outline: 0px;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
}}
QComboBox QAbstractItemView::item {{
    min-height: 34px;
    padding: 6px 12px;
    border-radius: 8px;
    margin: 1px 2px;
}}
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{
    background-color: #4f46e5;
    color: #ffffff;
}}

/* macOS 스타일 스핀박스 · 날짜 · 시간 입력 화살표 */
QSpinBox::up-button, QDoubleSpinBox::up-button, QTimeEdit::up-button, QDateEdit::up-button, QDateTimeEdit::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button, QTimeEdit::down-button, QDateEdit::down-button, QDateTimeEdit::down-button {{
    width: 24px;
    border: none;
    background: transparent;
    border-radius: 6px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QTimeEdit::up-button:hover, QDateEdit::up-button:hover, QDateTimeEdit::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover, QTimeEdit::down-button:hover, QDateEdit::down-button:hover, QDateTimeEdit::down-button:hover {{
    background-color: {t["nav_hover"]};
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QTimeEdit::up-arrow, QDateEdit::up-arrow, QDateTimeEdit::up-arrow {{
    image: url("{svgs['chevron_up']}");
    width: 12px;
    height: 12px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QTimeEdit::down-arrow, QDateEdit::down-arrow, QDateTimeEdit::down-arrow {{
    image: url("{svgs['chevron_down']}");
    width: 12px;
    height: 12px;
}}

/* macOS 스타일 계정 선택 위젯 & 팝오버 메뉴 */
QPushButton#MacAccountPicker {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 14px;
    padding: 0px;
    text-align: left;
}}
QPushButton#MacAccountPicker:hover {{
    background-color: {t["surface_alt"]};
    border-color: #818cf8;
}}
QPushButton#MacAccountPicker:pressed {{
    background-color: {t["nav_active_bg"]};
    border-color: #6366f1;
}}
QLabel#MacChevronPill {{
    background-color: {t["nav_active_bg"]};
    border-radius: 7px;
}}
QMenu#MacAccountMenu, QMenu {{
    background-color: {t["popover_bg"]};
    color: {t["text"]};
    border: 1px solid {t["popover_border"]};
    border-radius: 14px;
    padding: 7px;
    font-size: 14.5px;
}}
QMenu#MacAccountMenu::item, QMenu::item {{
    padding: 9px 16px;
    border-radius: 8px;
    margin: 2px 2px;
    min-width: 150px;
}}
QMenu#MacAccountMenu::item:selected, QMenu::item:selected {{
    background-color: #4f46e5;
    color: #ffffff;
}}
QMenu#MacAccountMenu::item:disabled, QMenu::item:disabled {{
    color: {t["text_muted"]};
    background: transparent;
}}
QMenu#MacAccountMenu::icon, QMenu::icon {{
    padding-left: 4px;
}}
QMenu#MacAccountMenu::separator, QMenu::separator {{
    height: 1px;
    background-color: {t["border"]};
    margin: 6px 10px;
}}

/* macOS 스타일 팝업 · 다이얼로그 · 캘린더 · 툴팁 */
QDialog, QMessageBox, QWizard {{
    background-color: {t["bg"]};
    color: {t["text"]};
}}
QWizard > QWidget > QFrame, QWizard > QFrame {{
    background-color: {t["bg"]};
    border: none;
}}
/* QWizard의 구분선은 팔레트 Base 색 줄을 함께 그려 다크 테마에서 흰 줄이 된다. */
QWizard > QWidget > .QWidget {{
    background-color: {t["bg"]};
}}
QMessageBox QLabel {{
    font-size: 15px;
    color: {t["text"]};
    padding: 4px 2px;
}}
QMessageBox QDialogButtonBox {{
    dialogbuttonbox-buttons-have-icons: 0;
}}
QToolTip {{
    background-color: {t["popover_bg"]};
    color: {t["text"]};
    border: 1px solid {t["popover_border"]};
    border-radius: 9px;
    padding: 6px 10px;
    font-size: 13px;
}}
QCalendarWidget QWidget {{
    background-color: {t["surface"]};
    color: {t["text"]};
    alternate-background-color: {t["surface_alt"]};
}}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background-color: {t["surface_alt"]};
    border-bottom: 1px solid {t["border"]};
    padding: 6px;
}}
QCalendarWidget QToolButton {{
    color: {t["text"]};
    background: transparent;
    border-radius: 8px;
    padding: 5px 10px;
    font-weight: 700;
}}
QCalendarWidget QToolButton:hover {{
    background-color: {t["nav_hover"]};
}}
QCalendarWidget QAbstractItemView:enabled {{
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
    border-radius: 8px;
    outline: 0px;
}}
QProgressBar {{
    background-color: {t["chip_bg"]};
    border: none;
    border-radius: 6px;
    min-height: 12px;
    max-height: 12px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4f46e5, stop:1 #ec4899);
    border-radius: 6px;
}}

/* 드래그앤드롭 미디어 리스트 */
QListWidget {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border"]};
    border-radius: 10px;
    font-size: 14.5px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 8px 10px;
    border-radius: 8px;
}}
QListWidget#DropZone {{
    background-color: {t["drop_bg"]};
    border: 2px dashed {t["drop_border"]};
    border-radius: 14px;
    padding: 8px;
    color: {t["text"]};
}}
QListWidget#DropZone::item {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    padding: 8px;
    margin: 3px;
}}
QListWidget#DropZone::item:selected {{
    border: 2px solid #6366f1;
    background-color: {t["nav_active_bg"]};
}}

/* 인스타 피드 미리보기 프레임 */
QFrame#InstaPreviewCard {{
    background-color: {t["insta_bg"]};
    border: 1.5px solid {t["border"]};
    border-radius: 18px;
}}

QLabel#PreviewBox {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    color: {t["text_muted"]};
}}

/* 테이블 */
QTableWidget {{
    background-color: {t["surface"]};
    alternate-background-color: {t["table_alt"]};
    color: {t["text"]};
    font-size: 14px;
    border: 1.5px solid {t["border"]};
    border-radius: 12px;
    gridline-color: {t["border"]};
    selection-background-color: {t["nav_active_bg"]};
    selection-color: {t["text"]};
}}
QTableWidget::item {{
    padding: 6px 10px;
}}
QHeaderView::section {{
    background-color: {t["table_head"]};
    border: none;
    border-bottom: 1.5px solid {t["border"]};
    padding: 10px 12px;
    font-weight: 700;
    color: {t["text_muted"]};
    font-size: 13px;
}}
QTableCornerButton::section {{
    background-color: {t["table_head"]};
    border: none;
}}

/* 탭 */
QTabWidget::pane {{
    border: 1.5px solid {t["border"]};
    background-color: {t["surface"]};
    border-radius: 14px;
    padding: 14px;
}}
QTabBar QToolButton {{
    background-color: {t["surface_alt"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
}}
QTabBar::tab {{
    padding: 11px 10px;
    font-size: 14.5px;
    background: transparent;
    color: {t["text_muted"]};
    font-weight: 600;
    border-bottom: 2.5px solid transparent;
    margin-right: 4px;
}}
QTabBar::tab:selected {{
    color: {t["nav_active_fg"]};
    border-bottom: 2.5px solid #6366f1;
    font-weight: 700;
}}

/* 슬림 스크롤바 */
QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 9px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t["scroll_handle"]};
    border-radius: 4px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    border: none;
    background: transparent;
}}
QCheckBox {{
    spacing: 10px;
    font-size: 14.5px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 20px;
    height: 20px;
    border-radius: 6px;
    border: 1.5px solid {t["border_strong"]};
    background-color: {t["surface"]};
}}
QCheckBox::indicator:hover {{
    border-color: #6366f1;
}}
QCheckBox::indicator:checked {{
    background-color: #4f46e5;
    border-color: #4f46e5;
    image: url("{svgs['check_white']}");
}}
QLabel {{
    background: transparent;
}}
QFormLayout QLabel {{
    font-size: 14.5px;
    font-weight: 600;
}}
"""


APP_STYLESHEET = get_stylesheet("light")


def apply_elevation(widget: QWidget, blur: int = 22, alpha: int = 20, offset_y: int = 6) -> None:
    """소프트 드롭 섀도우 적용 (오프스크린/저사양 환경에서도 안전)."""
    try:
        eff = QGraphicsDropShadowEffect(widget)
        eff.setBlurRadius(blur)
        eff.setOffset(0, offset_y)
        eff.setColor(QColor(15, 23, 42, alpha))
        widget.setGraphicsEffect(eff)
    except Exception:
        pass
