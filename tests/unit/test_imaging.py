"""이미지 정규화, 3단계 템플릿 탐색, Mode 1/2/3 합성 회귀 테스트."""

import json
from pathlib import Path

from PIL import Image

from olligi.core.config import TemplateConfig
from olligi.core.models import ComposeMode, TemplateSource
from olligi.imaging.composer import render_post_images
from olligi.imaging.normalizer import load_normalized_rgb
from olligi.imaging.template_resolver import resolve_template


def test_exif_transpose_applied(tmp_path: Path):
    img = Image.new("RGB", (400, 200), (20, 80, 200))
    exif = img.getexif()
    exif[274] = 6  # Rotate 90 CW
    p = tmp_path / "rotated.jpg"
    img.save(p, format="JPEG", exif=exif)
    normalized = load_normalized_rgb(p)
    assert normalized.size == (200, 400)
    assert normalized.mode == "RGB"


def test_template_resolver_three_tiers(tmp_path: Path):
    post_dir = tmp_path / "post"
    shared_dir = tmp_path / "shared"
    post_dir.mkdir()
    shared_dir.mkdir()

    # 3순위: 둘 다 없으면 내장 미니멀 프레임
    m3 = resolve_template(post_dir, "일상_기록", "4:5", shared_dir, ai_orchestrator=None)
    assert m3.source == TemplateSource.BUILTIN
    assert m3.path.exists()

    # 2순위: 공용 기본 프레임
    Image.new("RGBA", (100, 100), (255, 255, 255, 80)).save(shared_dir / "default_frame_4x5.png")
    m2 = resolve_template(post_dir, "일상_기록", "4:5", shared_dir)
    assert m2.source == TemplateSource.SHARED_DEFAULT

    # 2순위: rules.json 키워드 매칭 우선
    Image.new("RGBA", (100, 100), (255, 0, 0, 80)).save(shared_dir / "event_frame.png")
    (shared_dir / "rules.json").write_text(
        json.dumps({"keyword_rules": [{"name": "event", "keywords": ["이벤트"], "file": "event_frame.png"}]}),
        encoding="utf-8",
    )
    m_rule = resolve_template(post_dir, "주말_이벤트_안내", "4:5", shared_dir)
    assert m_rule.source == TemplateSource.SHARED_RULE
    assert m_rule.path.name == "event_frame.png"

    # 1순위: 게시물 폴더 내 전용 템플릿
    Image.new("RGBA", (100, 100), (0, 255, 0, 80)).save(post_dir / "template.png")
    m1 = resolve_template(post_dir, "주말_이벤트_안내", "4:5", shared_dir)
    assert m1.source == TemplateSource.FOLDER


def test_render_all_three_compose_modes(tmp_path: Path):
    src1 = tmp_path / "p1.jpg"
    src2 = tmp_path / "p2.png"
    tpl = tmp_path / "tpl.png"
    Image.new("RGB", (1400, 900), (90, 130, 220)).save(src1)
    Image.new("RGBA", (900, 1400), (220, 110, 130, 200)).save(src2)
    Image.new("RGBA", (1080, 1350), (0, 0, 0, 0)).save(tpl)

    for mode, aspect, expected_size in [
        (ComposeMode.MODE_1, "4:5", (1080, 1350)),
        (ComposeMode.MODE_2, "1:1", (1080, 1080)),
        (ComposeMode.MODE_3, "1.91:1", (1080, 566)),
    ]:
        cfg = TemplateConfig(compose_mode=mode, aspect_ratio=aspect)
        out = render_post_images([src1, src2], tpl, tmp_path / mode.value, "테스트 한글 제목", cfg)
        assert len(out) == 2
        for asset in out:
            assert asset.rendered_path.exists()
            assert asset.file_size <= 8 * 1024 * 1024
            with Image.open(asset.rendered_path) as im:
                assert im.size == expected_size
                assert im.mode == "RGB"
