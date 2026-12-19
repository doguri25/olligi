""".txt 파일 선택, 인코딩 감지, 인스타그램 캡션 제한 검증 규칙."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

from olligi.core.models import DriveFile

PRIORITY_TXT_NAMES = ("caption.txt", "script.txt")
IGNORED_TXT_NAMES = {"caption_ai.txt", "readme.txt"}
HASHTAG_RE = re.compile(r"#[\w가-힣]+")
MARKDOWN_BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
MARKDOWN_HEADER_RE = re.compile(r"(?m)^#{1,6}\s+")


def select_caption_txt(files: Sequence[DriveFile | Path]) -> DriveFile | Path | None:
    """우선순위: caption.txt > script.txt > 알파벳 첫 .txt (caption_ai.txt, readme.txt 제외)."""
    txt_items: list[tuple[str, DriveFile | Path]] = []
    for item in files:
        name = item.name if isinstance(item, (DriveFile, Path)) else str(item)
        low = name.lower()
        if not low.endswith(".txt"):
            continue
        if low in IGNORED_TXT_NAMES:
            continue
        txt_items.append((low, item))

    if not txt_items:
        return None

    for preferred in PRIORITY_TXT_NAMES:
        for low, item in txt_items:
            if low == preferred:
                return item

    txt_items.sort(key=lambda pair: pair[0])
    return txt_items[0][1]


def decode_text_bytes(raw: bytes) -> str | None:
    """UTF-8(BOM 포함) → CP949 → EUC-KR 순서로 디코딩한다. 공백뿐이면 None을 반환한다."""
    if not raw:
        return None
    decoded: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            decoded = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        decoded = raw.decode("utf-8", errors="replace")
    cleaned = decoded.replace("\r\n", "\n").replace("\r", "\n").strip()
    return cleaned or None


def read_text_file(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    return decode_text_bytes(path.read_bytes())


def extract_hashtags(text: str) -> list[str]:
    return HASHTAG_RE.findall(text)


def strip_markdown_noise(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) >= 2 and cleaned[0] in ('"', "'") and cleaned[-1] == cleaned[0]:
        cleaned = cleaned[1:-1].strip()
    cleaned = MARKDOWN_BOLD_RE.sub(r"\1", cleaned)
    cleaned = MARKDOWN_HEADER_RE.sub("", cleaned)
    return cleaned.strip()


def normalize_hashtag(tag: str) -> str:
    t = tag.strip()
    if not t:
        return ""
    if not t.startswith("#"):
        t = "#" + t
    t = re.sub(r"\s+", "", t)
    return t


def enforce_hashtag_limit(text: str, max_hashtags: int = 30) -> str:
    """해시태그가 max_hashtags를 초과하면 뒤쪽 태그부터 제거한다."""
    count = 0

    def _repl(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        if count <= max_hashtags:
            return match.group(0)
        return ""

    result = HASHTAG_RE.sub(_repl, text)
    # 정리: 연속 공백 및 빈 꼬리 줄 축소
    lines = [re.sub(r"[ \t]{2,}", " ", ln).rstrip() for ln in result.splitlines()]
    return "\n".join(lines).strip()


def sanitize_and_validate_caption(
    text: str,
    fixed_hashtags: Sequence[str] = (),
    footer_text: str = "",
    max_length: int = 2200,
    max_hashtags: int = 30,
) -> str:
    """마크다운 노이즈 제거, 고정 문구/해시태그 병합, 2,200자/30해시태그 제한을 적용한다."""
    body = strip_markdown_noise(text)

    normalized_fixed = [normalize_hashtag(h) for h in fixed_hashtags]
    normalized_fixed = [h for h in normalized_fixed if len(h) > 1]
    existing_lower = {t.lower() for t in extract_hashtags(body)}
    missing_fixed = [h for h in normalized_fixed if h.lower() not in existing_lower]

    footer_clean = footer_text.strip()
    suffix_parts: list[str] = []
    if footer_clean and footer_clean not in body:
        suffix_parts.append(footer_clean)
    if missing_fixed:
        suffix_parts.append(" ".join(missing_fixed))

    suffix = ("\n\n" + "\n\n".join(suffix_parts)) if suffix_parts else ""

    # 먼저 전체 조합에서 해시태그 제한 계산 (고정 해시태그 우선 보존)
    if suffix:
        suffix_tags = extract_hashtags(suffix)
        allowed_body_tags = max(0, max_hashtags - len(suffix_tags))
        body = enforce_hashtag_limit(body, max_hashtags=allowed_body_tags)
    else:
        body = enforce_hashtag_limit(body, max_hashtags=max_hashtags)

    combined = (body + suffix).strip() if body else suffix.strip()

    if len(combined) > max_length:
        # 고정 꼬리말/해시태그를 보존한 채 본문을 문장 경계에서 안전 절단
        reserve = len(suffix)
        budget = max(0, max_length - reserve - 1)  # 말줄임표 '…' 여유
        if budget > 0:
            truncated = body[:budget].rstrip()
            cut_idx = max(truncated.rfind("\n"), truncated.rfind(". "), truncated.rfind(" "))
            if cut_idx > int(budget * 0.6):
                truncated = truncated[:cut_idx].rstrip()
            combined = (truncated + "…" + suffix).strip()
        else:
            combined = combined[:max_length].rstrip()

    # 최종 해시태그 한도 재확인
    return enforce_hashtag_limit(combined, max_hashtags=max_hashtags)


def derive_headline_from_folder(folder_name: str) -> str:
    """폴더명에서 날짜 접두어/구분자를 정리해 Mode 1/2 기본 헤드라인을 생성한다."""
    cleaned = re.sub(r"^\d{4}[-_.]?\d{2}[-_.]?\d{2}[-_\s]*", "", folder_name).strip()
    cleaned = re.sub(r"(_완료|_보류|_오류)+$", "", cleaned).strip()
    cleaned = cleaned.replace("_", " ").strip()
    return cleaned or folder_name
