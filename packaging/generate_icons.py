"""올리기도우미 크로스 플랫폼 앱 아이콘 생성기 (PNG / ICO / macOS ICNS)."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "packaging" / "assets"


def draw_icon(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 라운드 사각형 그라데이션 배경 (인디고 -> 바이올렛)
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    pad = int(size * 0.04)
    radius = int(size * 0.22)
    md.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)

    bg = Image.new("RGBA", (size, size), (79, 70, 229, 255))
    bd = ImageDraw.Draw(bg)
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(79 + (168 - 79) * t)
        g = int(70 + (85 - 70) * t)
        b = int(229 + (247 - 229) * t)
        bd.line([(0, y), (size, y)], fill=(r, g, b, 255))
    img.paste(bg, (0, 0), mask)

    # 프레임 링 + 중앙 업로드 화살표 심볼
    ring_pad = int(size * 0.16)
    ring_w = max(8, int(size * 0.032))
    draw.rounded_rectangle(
        [ring_pad, ring_pad, size - ring_pad, size - ring_pad],
        radius=int(size * 0.14),
        outline=(255, 255, 255, 220),
        width=ring_w,
    )

    cx = size // 2
    tri = [
        (cx, int(size * 0.27)),
        (int(size * 0.31), int(size * 0.52)),
        (int(size * 0.69), int(size * 0.52)),
    ]
    draw.polygon(tri, fill=(255, 255, 255, 250))
    bar_w = int(size * 0.13)
    draw.rounded_rectangle(
        [cx - bar_w // 2, int(size * 0.48), cx + bar_w // 2, int(size * 0.72)],
        radius=int(size * 0.03),
        fill=(255, 255, 255, 250),
    )
    return img


def generate_icns_macos(png_path: Path, icns_path: Path) -> None:
    """Pillow로 macOS ICNS를 직접 저장한다 (iconutil 샌드박스 제약 회피 및 크로스 플랫폼 호환)."""
    with Image.open(png_path) as img:
        img.convert("RGBA").save(icns_path, format="ICNS")


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = draw_icon(1024)
    png_path = ASSETS / "olligi.png"
    ico_path = ASSETS / "olligi.ico"
    icon.save(png_path, format="PNG")
    icon.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Generated {png_path} and {ico_path}")

    if platform.system() == "Darwin":
        icns_path = ASSETS / "olligi.icns"
        generate_icns_macos(png_path, icns_path)
        print(f"Generated {icns_path}")


if __name__ == "__main__":
    main()
