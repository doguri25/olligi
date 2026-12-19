"""올리기도우미 Qt 스타일시트."""

APP_STYLESHEET = """
QMainWindow, QWidget {
    font-family: "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans CJK KR", sans-serif;
    font-size: 13px;
    color: #18181b;
    background-color: #f7f7f9;
}
#Sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e4e4e7;
    min-width: 205px;
    max-width: 205px;
}
#BrandTitle {
    font-size: 18px;
    font-weight: 700;
    color: #111827;
}
#BrandSub {
    font-size: 11px;
    color: #6b7280;
}
QPushButton#NavBtn {
    text-align: left;
    padding: 10px 14px;
    border-radius: 8px;
    border: none;
    background: transparent;
    color: #3f3f46;
    font-weight: 500;
}
QPushButton#NavBtn:hover {
    background-color: #f1f5f9;
}
QPushButton#NavBtn:checked {
    background-color: #e0e7ff;
    color: #3730a3;
    font-weight: 700;
}
QFrame#Card {
    background-color: #ffffff;
    border: 1px solid #e4e4e7;
    border-radius: 12px;
}
QLabel#CardTitle {
    font-size: 12px;
    color: #6b7280;
    font-weight: 600;
}
QLabel#CardValue {
    font-size: 24px;
    color: #09090b;
    font-weight: 700;
}
QPushButton#PrimaryBtn {
    background-color: #4f46e5;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #4338ca;
}
QPushButton#SecondaryBtn {
    background-color: #ffffff;
    color: #1f2937;
    border: 1px solid #d4d4d8;
    border-radius: 8px;
    padding: 7px 14px;
}
QPushButton#SecondaryBtn:hover {
    background-color: #f4f4f5;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    border: 1px solid #d4d4d8;
    border-radius: 6px;
    padding: 6px 8px;
}
QTableWidget {
    background-color: #ffffff;
    border: 1px solid #e4e4e7;
    border-radius: 8px;
    gridline-color: #f4f4f5;
}
QHeaderView::section {
    background-color: #f8fafc;
    border: none;
    border-bottom: 1px solid #e4e4e7;
    padding: 6px 8px;
    font-weight: 600;
    color: #475569;
}
QTabWidget::pane {
    border: 1px solid #e4e4e7;
    background-color: #ffffff;
    border-radius: 8px;
    padding: 8px;
}
QTabBar::tab {
    padding: 8px 14px;
    background: #f1f5f9;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background: #ffffff;
    font-weight: 700;
    color: #4338ca;
}
"""
