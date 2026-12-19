"""올리기도우미 (Olligi) 모던 스튜디오 Qt 스타일시트 (라이트 / 다크 테마, 대형 가독성 스케일)."""

from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget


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
    }


def get_stylesheet(theme: str = "light") -> str:
    t = _tokens(theme)
    return f"""
QMainWindow, QWidget {{
    font-family: "Apple SD Gothic Neo", "Pretendard", "Malgun Gothic", "Noto Sans CJK KR", sans-serif;
    font-size: 15px;
    color: {t["text"]};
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
    padding: 13px 16px;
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
    padding: 12px 22px;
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
    padding: 12px 22px;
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
    border: 1.5px solid rgba(255, 255, 255, 0.38);
    border-radius: 12px;
    padding: 11px 18px;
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
    padding: 10px 18px;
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
    padding: 10px 18px;
    min-height: 42px;
    font-size: 14.5px;
    font-weight: 600;
}}
QPushButton#ChipBtn, QPushButton#DayChip {{
    background-color: {t["chip_bg"]};
    color: {t["chip_fg"]};
    border: 1.5px solid {t["border"]};
    border-radius: 16px;
    padding: 8px 15px;
    min-height: 36px;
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

/* 입력 폼 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QDateEdit {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 10px;
    padding: 9px 12px;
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
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QTimeEdit:focus, QDateEdit:focus {{
    border: 2px solid #6366f1;
}}
QComboBox QAbstractItemView {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["border_strong"]};
    font-size: 14.5px;
    selection-background-color: #6366f1;
    selection-color: #ffffff;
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

/* 탭 */
QTabWidget::pane {{
    border: 1.5px solid {t["border"]};
    background-color: {t["surface"]};
    border-radius: 14px;
    padding: 14px;
}}
QTabBar::tab {{
    padding: 11px 18px;
    font-size: 14.5px;
    background: transparent;
    color: {t["text_muted"]};
    font-weight: 600;
    border-bottom: 2.5px solid transparent;
    margin-right: 6px;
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
QScrollArea {{
    border: none;
    background: transparent;
}}
QCheckBox {{
    spacing: 10px;
    font-size: 14.5px;
    background: transparent;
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
