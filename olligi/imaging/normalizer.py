"""이미지 정규화: HEIC 지원, EXIF 회전 보정, sRGB 변환, 비율 맞춤, JPEG 8MB 이하 압축."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "1.91:1": (1080, 566),
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}
MAX_JPEG_BYTES = 8 * 1024 * 1024  # Instagram Graph API 8MB 제한

_HEIF_REGISTERED = False


def register_heif() -> None:
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        pass
    _HEIF_REGISTERED = True


def detect_aspect_ratio(width: int, height: int) -> str:
    if height <= 0:
        return "1:1"
    ratio = width / height
    if ratio >= 1.45:
        return "1.91:1"
    if ratio <= 0.9:
        return "4:5"
    return "1:1"


def choose_target_aspect(first_image_path: Path, configured_aspect: str = "4:5") -> str:
    if configured_aspect in ASPECT_DIMENSIONS:
        return configured_aspect
    register_heif()
    with Image.open(first_image_path) as img:
        img = ImageOps.exif_transpose(img)
        return detect_aspect_ratio(img.width, img.height)


def load_normalized_rgb(image_path: Path) -> Image.Image:
    """이미지를 열어 EXIF 회전을 적용하고 sRGB/RGB 모드로 반환한다."""
    register_heif()
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw)
        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            bg.alpha_composite(rgba)
            return bg.convert("RGB")
        return img.convert("RGB")


def fit_to_canvas(
    img: Image.Image,
    target_size: tuple[int, int],
    padding_style: str = "CROP",
) -> Image.Image:
    """이미지를 Instagram 캔버스 크기로 맞춘다 (CROP / BLUR / SOLID_WHITE / SOLID_BLACK)."""
    tw, th = target_size
    style = (padding_style or "CROP").upper()
    if style == "CROP":
        return ImageOps.fit(img, (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))

    contained = ImageOps.contain(img, (tw, th), method=Image.Resampling.LANCZOS)
    if style == "SOLID_WHITE":
        canvas = Image.new("RGB", (tw, th), (255, 255, 255))
    elif style == "SOLID_BLACK":
        canvas = Image.new("RGB", (tw, th), (18, 18, 22))
    else:  # BLUR
        bg = ImageOps.fit(img, (tw, th), method=Image.Resampling.LANCZOS)
        canvas = bg.filter(ImageFilter.GaussianBlur(radius=32))

    ox = (tw - contained.width) // 2
    oy = (th - contained.height) // 2
    canvas.paste(contained, (ox, oy))
    return canvas


def save_jpeg_under_limit(
    img: Image.Image,
    out_path: Path,
    initial_quality: int = 92,
    max_bytes: int = MAX_JPEG_BYTES,
) -> Path:
    """8MB 이하 JPEG가 될 때까지 품질을 단계적으로 낮춰 저장한다."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgb = img.convert("RGB")
    qualities = [initial_quality, 85, 78, 70, 62]
    # 중복 제거 및 내림차순 정렬
    ordered = sorted({q for q in qualities if 50 <= q <= 98}, reverse=True)
    for q in ordered:
        rgb.save(out_path, format="JPEG", quality=q, optimize=True, progressive=True)
        if out_path.stat().st_size <= max_bytes:
            return out_path
    return out_path
