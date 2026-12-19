"""3단계 템플릿 자동 판단 엔진 (1.폴더 내 → 2.공용 템플릿 폴더 → 3.AI 생성/내장 프레임)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from olligi.core.models import TemplateMatch, TemplateSource
from olligi.imaging.normalizer import ASPECT_DIMENSIONS, IMAGE_EXTENSIONS

FOLDER_TEMPLATE_NAMES = ("template.png", "template.jpg", "template.jpeg", "overlay.png")


def _natural_key(path: Path) -> list[int | str]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", path.name)]


def sorted_images(directory: Path) -> list[Path]:
    if not directory or not directory.exists() or not directory.is_dir():
        return []
    imgs = [
        p
        for p in directory.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    return sorted(imgs, key=_natural_key)


def filter_post_media_images(directory: Path) -> list[Path]:
    """게시물 폴더에서 템플릿 파일/숨김 파일/렌더 출력물을 제외한 실제 게시용 이미지 목록을 반환."""
    reserved = set(FOLDER_TEMPLATE_NAMES)
    imgs = [
        p
        for p in sorted_images(directory)
        if p.name.lower() not in reserved
    ]
    return imgs


def build_template_prompt(folder_name: str, aspect_ratio: str) -> str:
    return (
        f"Minimal, clean Instagram post frame template in {aspect_ratio} ratio "
        f"inspired by topic '{folder_name}'. Subtle neutral aesthetic, open center space, no text."
    )


def resolve_template(
    folder_dir: Path,
    folder_name: str,
    aspect_ratio: str,
    shared_templates_dir: Path | None,
    ai_orchestrator: Any | None = None,
    out_dir: Path | None = None,
) -> TemplateMatch:
    """템플릿 우선순위: 폴더 내 → 공용 폴더(rules.json → 비율 기본 → 첫 이미지) → AI/내장."""
    # 1순위: 게시물 폴더 내부
    for fname in FOLDER_TEMPLATE_NAMES:
        cand = folder_dir / fname
        if cand.exists() and cand.is_file():
            return TemplateMatch(path=cand, source=TemplateSource.FOLDER, aspect_ratio=aspect_ratio)
    # 대소문자 무관 검사
    for p in sorted_images(folder_dir):
        if p.name.lower() in FOLDER_TEMPLATE_NAMES:
            return TemplateMatch(path=p, source=TemplateSource.FOLDER, aspect_ratio=aspect_ratio)
    sub_tpl = folder_dir / "template"
    sub_imgs = sorted_images(sub_tpl)
    if sub_imgs:
        return TemplateMatch(path=sub_imgs[0], source=TemplateSource.FOLDER, aspect_ratio=aspect_ratio)

    # 2순위: 공용 템플릿 폴더 (올리기도우미_템플릿)
    if shared_templates_dir and shared_templates_dir.exists():
        rules_path = shared_templates_dir / "rules.json"
        if rules_path.exists():
            try:
                rules_data = json.loads(rules_path.read_text(encoding="utf-8"))
                for rule in rules_data.get("keyword_rules", []):
                    keywords = rule.get("keywords", [])
                    target_file = rule.get("file", "")
                    if target_file and any(kw in folder_name for kw in keywords):
                        cand = shared_templates_dir / target_file
                        if cand.exists():
                            return TemplateMatch(
                                path=cand,
                                source=TemplateSource.SHARED_RULE,
                                aspect_ratio=aspect_ratio,
                                rule_name=str(rule.get("name") or keywords[0]),
                            )
            except Exception:
                pass

        ratio_key = aspect_ratio.replace(":", "x")
        shared_imgs = sorted_images(shared_templates_dir)
        for cand in shared_imgs:
            if f"default_frame_{ratio_key}" in cand.stem.lower() or f"default_{ratio_key}" in cand.stem.lower():
                return TemplateMatch(
                    path=cand,
                    source=TemplateSource.SHARED_DEFAULT,
                    aspect_ratio=aspect_ratio,
                )
        if shared_imgs:
            return TemplateMatch(
                path=shared_imgs[0],
                source=TemplateSource.SHARED_FALLBACK,
                aspect_ratio=aspect_ratio,
            )

    # 3순위: AI 생성 (불가 시 내장 미니멀 프레임)
    w, h = ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1350))
    target_dir = out_dir or (folder_dir / "_rendered")
    ai_out = target_dir / "template_ai.png"
    if ai_orchestrator is not None:
        path, is_ai = ai_orchestrator.generate_template(
            prompt=build_template_prompt(folder_name, aspect_ratio),
            width=w,
            height=h,
            out_path=ai_out,
            allow_builtin_fallback=True,
        )
        return TemplateMatch(
            path=path,
            source=TemplateSource.AI_GENERATED if is_ai else TemplateSource.BUILTIN,
            aspect_ratio=aspect_ratio,
        )

    from olligi.providers.ai_orchestrator import create_builtin_minimal_frame

    path = create_builtin_minimal_frame(w, h, ai_out)
    return TemplateMatch(path=path, source=TemplateSource.BUILTIN, aspect_ratio=aspect_ratio)
