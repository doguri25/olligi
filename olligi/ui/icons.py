"""올리기도우미 (Olligi) 전용 커스텀 벡터(SVG) 아이콘 라이브러리.

기본 시스템 이모지를 전혀 사용하지 않고, 24×24 통일 그리드·라운디드 라인 아트의
HiDPI(2x) 벡터 아이콘과 그라데이션 브랜드 로고를 제공한다.
"""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QWidget

_WRAP = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
    'fill="none" stroke="{color}" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)

ICON_SVGS: dict[str, str] = {
    "dashboard": (
        '<rect x="3" y="3" width="8" height="8" rx="2"/>'
        '<rect x="13" y="3" width="8" height="5" rx="2"/>'
        '<rect x="13" y="10" width="8" height="11" rx="2"/>'
        '<rect x="3" y="13" width="8" height="8" rx="2"/>'
    ),
    "compose": (
        '<path d="M12 20h9"/>'
        '<path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/>'
    ),
    "drive_queue": (
        '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
        '<path d="M12 11v5"/>'
        '<path d="m9.5 13.5 2.5-2.5 2.5 2.5"/>'
    ),
    "studio": (
        '<rect x="3" y="3" width="18" height="18" rx="3"/>'
        '<circle cx="9" cy="9" r="2"/>'
        '<path d="m21 15-4.5-4.5L7 20"/>'
    ),
    "logs": (
        '<path d="M8 6h12"/>'
        '<path d="M8 12h12"/>'
        '<path d="M8 18h12"/>'
        '<circle cx="4" cy="6" r="1" fill="{color}"/>'
        '<circle cx="4" cy="12" r="1" fill="{color}"/>'
        '<circle cx="4" cy="18" r="1" fill="{color}"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 '
        '1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9'
        'a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9'
        'a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    "sun": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/>'
    ),
    "moon": (
        '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>'
    ),
    "sparkles": (
        '<path d="M12 3l1.8 4.8L18.6 9.6l-4.8 1.8L12 16.2l-1.8-4.8L5.4 9.6l4.8-1.8L12 3z"/>'
        '<path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/>'
    ),
    "calendar": (
        '<rect x="3" y="5" width="18" height="16" rx="2.5"/>'
        '<path d="M16 3v4M8 3v4M3 10h18"/>'
        '<circle cx="9" cy="15" r="1" fill="{color}"/>'
        '<circle cx="15" cy="15" r="1" fill="{color}"/>'
    ),
    "send": (
        '<path d="M22 2 11 13"/>'
        '<path d="M22 2 15 22l-4-9-9-4 20-7z"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M12 7v5l3.5 2"/>'
    ),
    "bolt": (
        '<path d="M13 2 4 14h7l-1 8 10-12h-7l1-8z"/>'
    ),
    "clipboard": (
        '<rect x="8" y="3" width="8" height="4" rx="1"/>'
        '<path d="M8 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/>'
        '<path d="M9 12h6M9 16h4"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7"/>'
        '<path d="m21 21-4.35-4.35"/>'
    ),
    "browser": (
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M3.6 9h16.8M3.6 15h16.8"/>'
        '<path d="M12 3a13.5 13.5 0 0 1 0 18M12 3a13.5 13.5 0 0 0 0 18"/>'
    ),
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": (
        '<path d="M4 7h16"/>'
        '<path d="M9 7V4h6v3"/>'
        '<path d="M6 7l1 13a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-13"/>'
        '<path d="M10 11v6M14 11v6"/>'
    ),
    "refresh": (
        '<path d="M21 12a9 9 0 1 1-2.64-6.36"/>'
        '<path d="M21 4v5h-5"/>'
    ),
    "check": '<path d="m5 13 4 4L19 7"/>',
    "wand": (
        '<path d="m15 4-1 2-2 1 2 1 1 2 1-2 2-1-2-1-1-2z"/>'
        '<path d="M4 20 14 10"/>'
        '<path d="m11 7 6 6"/>'
    ),
    "photo": (
        '<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
        '<circle cx="8.5" cy="9.5" r="1.5"/>'
        '<path d="m21 15-5-5L6 20"/>'
    ),
    "video": (
        '<rect x="3" y="6" width="13" height="12" rx="2.5"/>'
        '<path d="m16 10 5-3v10l-5-3z"/>'
    ),
    "up": '<path d="m6 15 6-6 6 6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "user_plus": (
        '<circle cx="9.5" cy="8" r="4"/>'
        '<path d="M3 20a6.5 6.5 0 0 1 13 0"/>'
        '<path d="M19 8v6M16 11h6"/>'
    ),
    "key": (
        '<circle cx="8" cy="15" r="4"/>'
        '<path d="m11 12 9-9"/>'
        '<path d="m16 7 3 3M14 9l2.5 2.5"/>'
    ),
    "heart": (
        '<path d="M20.8 5.6a5 5 0 0 0-7.1 0L12 7.3l-1.7-1.7a5 5 0 1 0-7.1 7.1l1.7 1.7L12 21.5l7.1-7.1 1.7-1.7a5 5 0 0 0 0-7.1z"/>'
    ),
    "comment": (
        '<path d="M21 12a8.5 8.5 0 0 1-12.5 7.5L3 21l1.6-5.2A8.5 8.5 0 1 1 21 12z"/>'
    ),
    "share": (
        '<path d="M22 3 9 12"/>'
        '<path d="M22 3 15 21l-3-7-7-3 17-8z"/>'
    ),
    "bookmark": (
        '<path d="M6 4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v17l-6-4-6 4V4z"/>'
    ),
    "download": (
        '<path d="M12 3v12"/>'
        '<path d="m7 10 5 5 5-5"/>'
        '<path d="M4 20h16"/>'
    ),
    "chevron_up_down": (
        '<path d="m7 15 5 5 5-5"/>'
        '<path d="m7 9 5-5 5 5"/>'
    ),
    "chevron_down": '<path d="m6 9 6 6 6-6"/>',
    "external_link": (
        '<path d="M15 3h6v6"/>'
        '<path d="M10 14 21 3"/>'
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
    ),
}

_BRAND_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="og" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#4f46e5"/>
      <stop offset="55%" stop-color="#7c3aed"/>
      <stop offset="100%" stop-color="#ec4899"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#og)"/>
  <rect x="13" y="13" width="38" height="38" rx="10" fill="none" stroke="#ffffff" stroke-opacity="0.88" stroke-width="3.2"/>
  <path d="M32 22 21 34h7v10h8V34h7L32 22z" fill="#ffffff"/>
</svg>
"""


def theme_icon_color(theme: str = "light", role: str = "default") -> str:
    """라이트/다크 테마 및 용도에 맞는 벡터 아이콘 색상을 반환한다."""
    if role == "on_primary":
        return "#ffffff"
    if role == "accent":
        return "#a5b4fc" if theme == "dark" else "#4f46e5"
    if role == "danger":
        return "#fca5a5" if theme == "dark" else "#b91c1c"
    if role == "muted":
        return "#94a3b8" if theme == "dark" else "#64748b"
    if role == "active":
        return "#c7d2fe" if theme == "dark" else "#4338ca"
    return "#e2e8f0" if theme == "dark" else "#334155"


def _render_svg_bytes(svg: str, size: int) -> QPixmap:
    dpr = 2
    px = max(8, size * dpr)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pix = QPixmap(px, px)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter)
    painter.end()
    pix.setDevicePixelRatio(float(dpr))
    return pix


_PIXMAP_CACHE: dict[tuple[str, str, int], QPixmap] = {}


def svg_pixmap(name: str, color: str = "#334155", size: int = 22) -> QPixmap:
    key = (name, color, size)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    body = ICON_SVGS.get(name, ICON_SVGS["sparkles"]).replace("{color}", color)
    svg = _WRAP.format(color=color, body=body)
    pix = _render_svg_bytes(svg, size=size)
    _PIXMAP_CACHE[key] = pix
    return pix


def svg_icon(name: str, color: str = "#334155", size: int = 22) -> QIcon:
    return QIcon(svg_pixmap(name=name, color=color, size=size))


def set_themed_icon(btn: QPushButton, name: str, role: str = "default", size: int = 18, theme: str = "light") -> None:
    """테마가 바뀌면 refresh_themed_icons()가 다시 칠할 수 있게 아이콘 정보를 버튼에 함께 저장한다."""
    btn.setProperty("themed_icon", [name, role, size])
    btn.setIcon(svg_icon(name, theme_icon_color(theme, role), size))
    btn.setIconSize(QSize(size, size))


def refresh_themed_icons(root: QWidget, theme: str) -> None:
    for btn in root.findChildren(QPushButton):
        spec = btn.property("themed_icon")
        if spec:
            name, role, size = spec
            btn.setIcon(svg_icon(name, theme_icon_color(theme, role), int(size)))


def make_brand_pixmap(size: int = 44) -> QPixmap:
    key = ("__brand__", "", size)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    pix = _render_svg_bytes(_BRAND_SVG, size=size)
    _PIXMAP_CACHE[key] = pix
    return pix


def make_brand_icon(size: int = 64) -> QIcon:
    return QIcon(make_brand_pixmap(size=size))


def make_avatar_pixmap(text: str, size: int = 30) -> QPixmap:
    """인스타그램 계정 이니셜용 원형 그라데이션 아바타 픽스맵(캐시 적용)."""
    initial = (text or "O").lstrip("@")[:1].upper() or "O"
    key = ("__avatar__", initial, size)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    # 이니셜 해시 기반 부드러운 그라데이션 팔레트
    palettes = [
        ("#6366f1", "#ec4899"),
        ("#0ea5e9", "#6366f1"),
        ("#f59e0b", "#ef4444"),
        ("#10b981", "#0ea5e9"),
        ("#8b5cf6", "#ec4899"),
    ]
    c1, c2 = palettes[ord(initial) % len(palettes)]
    dpr = 2
    px = max(16, size * dpr)
    pix = QPixmap(px, px)
    pix.fill(QColor(0, 0, 0, 0))

    from PySide6.QtGui import QFont, QLinearGradient

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, px, px)
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(grad)
    painter.drawEllipse(0, 0, px, px)

    font = QFont()
    font.setPixelSize(int(px * 0.48))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(0, 0, px, px, Qt.AlignmentFlag.AlignCenter, initial)
    painter.end()

    pix.setDevicePixelRatio(float(dpr))
    _PIXMAP_CACHE[key] = pix
    return pix


def make_avatar_icon(text: str, size: int = 24) -> QIcon:
    return QIcon(make_avatar_pixmap(text=text, size=size))
