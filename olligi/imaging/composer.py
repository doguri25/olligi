"""이미지 템플릿 3가지 합성 모드 (Mode 1 기본 / Mode 2 카드뉴스 / Mode 3 비율보정+워터마크)."""

from __future__ import annotations

import platform
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from olligi.core.config import TemplateConfig
from olligi.core.models import ComposeMode, RenderedAsset
from olligi.imaging.normalizer import (
    ASPECT_DIMENSIONS,
    choose_target_aspect,
    fit_to_canvas,
    load_normalized_rgb,
    save_jpeg_under_limit,
)


def find_korean_font(custom_path: str = "", size: int = 44) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """OS별 기본 한글 TrueType/OpenType 폰트를 탐색한다."""
    candidates: list[str] = []
    if custom_path:
        candidates.append(str(Path(custom_path).expanduser()))

    system = platform.system()
    if system == "Darwin":
        candidates.extend(
            [
                "/System/Library/Fonts/AppleSDGothicNeo.ttc",
                "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
                "/Library/Fonts/NanumGothic.ttf",
            ]
        )
    elif system == "Windows":
        candidates.extend(
            [
                r"C:\Windows\Fonts\malgunbd.ttf",
                r"C:\Windows\Fonts\malgun.ttf",
                r"C:\Windows\Fonts\gulim.ttc",
            ]
        )
    else:  # Linux / Debian
        candidates.extend(
            [
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
                "/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
        )

    for path in candidates:
        if path and Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    lines: list[str] = []
    for para in text.splitlines():
        para = para.strip()
        if not para:
            continue
        current = ""
        for ch in para:
            cand = current + ch
            bbox = draw.textbbox((0, 0), cand, font=font)
            if bbox[2] - bbox[0] <= max_width or not current:
                current = cand
            else:
                lines.append(current.rstrip())
                current = ch.lstrip()
        if current:
            lines.append(current.rstrip())
    return lines[:3]


def _draw_watermark(
    base_rgba: Image.Image,
    text: str,
    position: str,
    opacity: float,
    font_path: str = "",
) -> None:
    if not text or opacity <= 0:
        return
    w, h = base_rgba.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = find_korean_font(font_path, size=max(22, min(w, h) // 36))
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad = max(24, min(w, h) // 28)

    if position == "top_left":
        x, y = pad, pad
    elif position == "top_right":
        x, y = w - tw - pad, pad
    elif position == "bottom_left":
        x, y = pad, h - th - pad
    else:
        x, y = w - tw - pad, h - th - pad

    alpha = int(255 * max(0.0, min(1.0, opacity)))
    # 은은한 그림자 + 텍스트
    draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, int(alpha * 0.55)))
    draw.text((x, y), text, font=font, fill=(255, 255, 255, alpha))
    base_rgba.alpha_composite(overlay)


def compose_mode1(
    photo: Image.Image,
    template_path: Path | None,
    target_size: tuple[int, int],
    headline: str,
    config: TemplateConfig,
) -> Image.Image:
    """Mode 1 (기본): PNG 프레임/오버레이 + 안전 영역 텍스트 자동 합성."""
    w, h = target_size
    base = fit_to_canvas(photo, (w, h), padding_style="CROP").convert("RGBA")

    if template_path and template_path.exists():
        try:
            with Image.open(template_path) as tpl_raw:
                tpl = ImageOps.exif_transpose(tpl_raw).convert("RGBA")
                tpl = tpl.resize((w, h), Image.Resampling.LANCZOS)
                # 불투명 이미지 템플릿이면 반투명 프레임이 아닌 배경으로 보고 중앙 사진 합성
                alpha_extrema = tpl.getchannel("A").getextrema()
                if alpha_extrema[0] == 255:
                    inset_w = int(w * 0.88)
                    inset_h = int(h * 0.72)
                    inner = ImageOps.fit(photo, (inset_w, inset_h), method=Image.Resampling.LANCZOS).convert("RGBA")
                    ox = (w - inset_w) // 2
                    oy = int(h * 0.08)
                    tpl.alpha_composite(inner, (ox, oy))
                    base = tpl
                else:
                    base.alpha_composite(tpl)
        except Exception:
            pass

    if config.enable_text_overlay and headline.strip():
        draw = ImageDraw.Draw(base)
        font = find_korean_font(config.custom_font_path, size=max(36, w // 22))
        max_w = int(w * 0.84)
        lines = _wrap_text(draw, headline, font, max_w)
        if lines:
            line_h = int((font.size if hasattr(font, "size") else 32) * 1.32)
            total_h = line_h * len(lines)
            start_y = h - total_h - max(70, h // 14)
            # 하단 텍스트 가독성 스크림
            scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(scrim)
            top_scrim = max(0, start_y - 60)
            for y in range(top_scrim, h):
                ratio = (y - top_scrim) / max(1, h - top_scrim)
                sd.line([(0, y), (w, y)], fill=(10, 14, 22, int(150 * ratio)))
            base.alpha_composite(scrim)
            draw = ImageDraw.Draw(base)
            for idx, ln in enumerate(lines):
                bbox = draw.textbbox((0, 0), ln, font=font)
                lw = bbox[2] - bbox[0]
                lx = (w - lw) // 2
                ly = start_y + idx * line_h
                draw.text((lx + 2, ly + 2), ln, font=font, fill=(0, 0, 0, 150))
                draw.text((lx, ly), ln, font=font, fill=(255, 255, 255, 248))

    _draw_watermark(base, config.watermark_text, config.watermark_position, config.watermark_opacity, config.custom_font_path)
    return base.convert("RGB")


def compose_mode2(
    photo: Image.Image,
    template_path: Path | None,
    target_size: tuple[int, int],
    headline: str,
    slide_index: int,
    slide_total: int,
    config: TemplateConfig,
) -> Image.Image:
    """Mode 2 (카드뉴스): 배경 템플릿 + 둥근 모서리 사진 + 슬라이드 배지 + 핵심 문구."""
    w, h = target_size
    if template_path and template_path.exists():
        try:
            with Image.open(template_path) as tpl_raw:
                bg = ImageOps.fit(
                    ImageOps.exif_transpose(tpl_raw).convert("RGB"),
                    (w, h),
                    method=Image.Resampling.LANCZOS,
                ).convert("RGBA")
        except Exception:
            bg = Image.new("RGBA", (w, h), (245, 243, 239, 255))
    else:
        bg = Image.new("RGBA", (w, h), (245, 243, 239, 255))

    # 상단 카드 영역: 사진 배치
    margin_x = int(w * 0.08)
    photo_w = w - margin_x * 2
    photo_h = int(h * 0.62)
    photo_y = int(h * 0.11)
    card_img = ImageOps.fit(photo, (photo_w, photo_h), method=Image.Resampling.LANCZOS).convert("RGBA")

    mask = Image.new("L", (photo_w, photo_h), 0)
    md = ImageDraw.Draw(mask)
    radius = max(20, min(photo_w, photo_h) // 24)
    md.rounded_rectangle([0, 0, photo_w, photo_h], radius=radius, fill=255)

    # 카드 그림자
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(shadow)
    sh_d.rounded_rectangle(
        [margin_x + 6, photo_y + 12, margin_x + photo_w + 6, photo_y + photo_h + 12],
        radius=radius,
        fill=(15, 23, 42, 60),
    )
    bg.alpha_composite(shadow)
    bg.paste(card_img, (margin_x, photo_y), mask)

    draw = ImageDraw.Draw(bg)
    # 상단 슬라이드 배지 (예: 01 / 04)
    badge_font = find_korean_font(config.custom_font_path, size=max(24, w // 38))
    badge_text = f"{slide_index + 1:02d} / {slide_total:02d}"
    bb = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    bx, by = w - margin_x - bw - 28, max(28, int(h * 0.04))
    draw.rounded_rectangle([bx, by, bx + bw + 28, by + bh + 18], radius=22, fill=(17, 24, 39, 225))
    draw.text((bx + 14, by + 7), badge_text, font=badge_font, fill=(255, 255, 255, 255))

    # 좌상단 브랜드 라벨
    brand = config.watermark_text or "@eueuruaa"
    draw.text((margin_x, by + 6), brand, font=badge_font, fill=(30, 41, 59, 230))

    # 하단 텍스트 박스
    if config.enable_text_overlay and headline.strip():
        box_y = photo_y + photo_h + int(h * 0.035)
        box_h = h - box_y - int(h * 0.045)
        panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        pd = ImageDraw.Draw(panel)
        pd.rounded_rectangle(
            [margin_x, box_y, w - margin_x, box_y + box_h],
            radius=20,
            fill=(255, 255, 255, 232),
        )
        bg.alpha_composite(panel)
        draw = ImageDraw.Draw(bg)
        title_font = find_korean_font(config.custom_font_path, size=max(32, w // 26))
        lines = _wrap_text(draw, headline, title_font, photo_w - 64)
        line_h = int((title_font.size if hasattr(title_font, "size") else 30) * 1.38)
        ty = box_y + max(24, (box_h - line_h * len(lines)) // 2)
        for idx, ln in enumerate(lines):
            draw.text((margin_x + 32, ty + idx * line_h), ln, font=title_font, fill=(17, 24, 39, 255))

    return bg.convert("RGB")


def compose_mode3(
    photo: Image.Image,
    template_path: Path | None,
    target_size: tuple[int, int],
    config: TemplateConfig,
) -> Image.Image:
    """Mode 3 (비율 보정 + 워터마크): 원본 구도를 보존하며 패딩/블러 + 얇은 프레임 + 워터마크."""
    w, h = target_size
    base = fit_to_canvas(photo, (w, h), padding_style=config.mode3_padding_style).convert("RGBA")

    if template_path and template_path.exists():
        try:
            with Image.open(template_path) as tpl_raw:
                tpl = ImageOps.exif_transpose(tpl_raw).convert("RGBA")
                if tpl.getchannel("A").getextrema()[0] < 255:
                    tpl = tpl.resize((w, h), Image.Resampling.LANCZOS)
                    base.alpha_composite(tpl)
        except Exception:
            pass

    _draw_watermark(base, config.watermark_text, config.watermark_position, config.watermark_opacity, config.custom_font_path)
    return base.convert("RGB")


def render_post_images(
    image_paths: list[Path],
    template_path: Path | None,
    out_dir: Path,
    headline: str,
    config: TemplateConfig,
    slide_headlines: list[str] | None = None,
) -> list[RenderedAsset]:
    """게시물 이미지 전체를 동일한 비율로 정규화하고 선택된 모드로 합성한다."""
    if not image_paths:
        return []
    aspect = choose_target_aspect(image_paths[0], configured_aspect=config.aspect_ratio)
    target_size = ASPECT_DIMENSIONS.get(aspect, (1080, 1350))
    total = len(image_paths)
    results: list[RenderedAsset] = []

    for idx, src in enumerate(image_paths):
        photo = load_normalized_rgb(src)
        slide_title = (
            slide_headlines[idx]
            if slide_headlines and idx < len(slide_headlines)
            else headline
        )
        if config.compose_mode == ComposeMode.MODE_2:
            rendered_img = compose_mode2(photo, template_path, target_size, slide_title, idx, total, config)
        elif config.compose_mode == ComposeMode.MODE_3:
            rendered_img = compose_mode3(photo, template_path, target_size, config)
        else:
            # Mode 1 (기본): 첫 슬라이드에만 헤드라인 기본 적용 (전체 캐러셀의 시각 피로 방지)
            title = slide_title if idx == 0 else ""
            rendered_img = compose_mode1(photo, template_path, target_size, title, config)

        out_path = out_dir / f"{idx + 1:02d}_final.jpg"
        save_jpeg_under_limit(rendered_img, out_path, initial_quality=config.jpeg_quality)
        results.append(
            RenderedAsset(
                sort_index=idx,
                source_path=src,
                rendered_path=out_path,
                mime_type="image/jpeg",
                width=target_size[0],
                height=target_size[1],
                file_size=out_path.stat().st_size,
            )
        )
    return results
