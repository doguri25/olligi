"""캡션 규칙 (.txt 우선순위, 인코딩, 제한 검증) 단위 테스트."""

from pathlib import Path

from olligi.core.caption_rules import (
    decode_text_bytes,
    derive_headline_from_folder,
    extract_hashtags,
    sanitize_and_validate_caption,
    select_caption_txt,
)
from olligi.core.models import DriveFile


def test_select_caption_txt_priority():
    files = [
        DriveFile(id="1", name="a_notes.txt", mime_type="text/plain"),
        DriveFile(id="2", name="caption_ai.txt", mime_type="text/plain"),
        DriveFile(id="3", name="script.txt", mime_type="text/plain"),
        DriveFile(id="4", name="readme.txt", mime_type="text/plain"),
        DriveFile(id="5", name="01.jpg", mime_type="image/jpeg"),
    ]
    assert select_caption_txt(files).name == "script.txt"  # type: ignore[union-attr]

    files.append(DriveFile(id="6", name="Caption.txt", mime_type="text/plain"))
    assert select_caption_txt(files).name == "Caption.txt"  # type: ignore[union-attr]


def test_select_caption_txt_fallback_alphabetical():
    files = [Path("z_memo.txt"), Path("b_copy.txt"), Path("caption_ai.txt"), Path("readme.txt")]
    assert select_caption_txt(files).name == "b_copy.txt"  # type: ignore[union-attr]


def test_decode_text_bytes_utf8_and_cp949_and_empty():
    assert decode_text_bytes("안녕하세요 올리기도우미".encode("utf-8-sig")) == "안녕하세요 올리기도우미"
    assert decode_text_bytes("한글 CP949 테스트".encode("cp949")) == "한글 CP949 테스트"
    assert decode_text_bytes(b"   \n\r\t  ") is None
    assert decode_text_bytes(b"") is None


def test_sanitize_caption_limits_length_and_hashtags():
    many_tags = " ".join(f"#태그{i}" for i in range(40))
    res = sanitize_and_validate_caption(
        f"## 제목\n**굵은 글씨** 테스트 본문\n{many_tags}",
        fixed_hashtags=["#올리기도우미", "eueuruaa"],
        footer_text="감사합니다.",
        max_length=2200,
        max_hashtags=30,
    )
    assert "**" not in res
    assert "##" not in res
    assert "감사합니다." in res
    assert "#올리기도우미" in res
    assert "#eueuruaa" in res
    assert len(extract_hashtags(res)) <= 30
    assert len(res) <= 2200

    long_body = "오늘의 기록입니다. " * 300
    truncated = sanitize_and_validate_caption(long_body, fixed_hashtags=["#고정"], max_length=500)
    assert len(truncated) <= 500
    assert "#고정" in truncated


def test_derive_headline_from_folder():
    assert derive_headline_from_folder("2026-12-19_신제품_소개") == "신제품 소개"
    assert derive_headline_from_folder("주말_이벤트_완료") == "주말 이벤트"
