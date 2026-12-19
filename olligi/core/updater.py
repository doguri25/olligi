"""GitHub Releases 기반 자동 업데이트 확인, 스트리밍 다운로드 및 설치 실행기."""

from __future__ import annotations

import os
import platform
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from olligi.core.config import get_updates_dir
from olligi.version import APP_VERSION, GITHUB_REPO_SLUG

_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    release_url: str = ""
    release_notes: str = ""
    asset_name: str = ""
    download_url: str = ""
    asset_size: int = 0
    published_at: str = ""


def parse_semver(version: str) -> tuple[int, int, int]:
    """'v1.4.0' / '1.4.0' 문자열에서 (major, minor, patch) 튜플을 추출한다."""
    m = _SEMVER_RE.search(version or "")
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    return parse_semver(latest) > parse_semver(current)


def format_bytes(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "-"
    units = ["B", "KB", "MB", "GB"]
    val = float(num_bytes)
    for u in units:
        if val < 1024 or u == units[-1]:
            return f"{val:.1f} {u}" if u != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} GB"


def select_platform_asset(
    assets: list[dict[str, Any]],
    system: str | None = None,
    machine: str | None = None,
) -> dict[str, Any] | None:
    """현재 OS에 맞는 릴리즈 설치 파일(.dmg / .exe / .deb)을 선택한다."""
    sys_name = system or platform.system()
    if sys_name == "Darwin":
        exts = (".dmg",)
    elif sys_name == "Windows":
        exts = (".exe", ".msi")
    else:
        exts = (".deb",)

    for ext in exts:
        for asset in assets:
            name = str(asset.get("name", "")).lower()
            if name.endswith(ext):
                return asset
    return None


def check_for_updates(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO_SLUG,
    http_client: httpx.Client | None = None,
    timeout: float = 8.0,
) -> UpdateInfo:
    """GitHub Releases latest API로 최신 버전을 확인한다."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Olligi/{current_version}",
    }
    if http_client is not None:
        resp = http_client.get(url, headers=headers, timeout=timeout)
    else:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            resp = client.get(url, headers=headers)

    if resp.status_code == 404:
        return UpdateInfo(
            current_version=current_version.lstrip("v"),
            latest_version=current_version.lstrip("v"),
            has_update=False,
        )
    resp.raise_for_status()
    data = resp.json()

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("v") or current_version.lstrip("v")
    curr = current_version.lstrip("v")
    asset = select_platform_asset(list(data.get("assets") or []))

    return UpdateInfo(
        current_version=curr,
        latest_version=latest,
        has_update=is_newer_version(latest, curr),
        release_url=str(data.get("html_url") or f"https://github.com/{repo}/releases/latest"),
        release_notes=str(data.get("body") or "").strip(),
        asset_name=str(asset.get("name") or "") if asset else "",
        download_url=str(asset.get("browser_download_url") or "") if asset else "",
        asset_size=int(asset.get("size") or 0) if asset else 0,
        published_at=str(data.get("published_at") or ""),
    )


def download_update_asset(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    http_client: httpx.Client | None = None,
    timeout: float = 120.0,
) -> Path:
    """설치 파일을 .part 임시 파일로 스트리밍 다운로드한 뒤 원자적으로 이동한다."""
    if not info.download_url or not info.asset_name:
        raise ValueError("다운로드 가능한 현재 OS용 설치 파일이 없습니다.")

    target_dir = dest_dir or get_updates_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    final_path = target_dir / info.asset_name
    part_path = target_dir / f"{info.asset_name}.part"

    def _stream(client: httpx.Client) -> None:
        with client.stream("GET", info.download_url, timeout=timeout) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or info.asset_size or 0)
            received = 0
            with open(part_path, "wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    received += len(chunk)
                    if progress_cb:
                        progress_cb(received, total)

    try:
        if http_client is not None:
            _stream(http_client)
        else:
            with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                _stream(client)
        os.replace(part_path, final_path)
    except Exception:
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        raise
    return final_path


def launch_downloaded_installer(file_path: Path) -> str:
    """다운로드된 OS별 설치 파일을 연다."""
    sys_name = platform.system()
    if sys_name == "Darwin":
        subprocess.Popen(["open", str(file_path)])
        return f"DMG 설치 이미지를 열었습니다: {file_path.name}\n앱을 Applications 폴더로 드래그해 덮어쓰면 업데이트됩니다."
    if sys_name == "Windows":
        subprocess.Popen([str(file_path)], shell=False)
        return f"설치 마법사를 실행했습니다: {file_path.name}"
    try:
        subprocess.Popen(["xdg-open", str(file_path)])
    except Exception:
        pass
    return f"다운로드 완료: {file_path}\n터미널에서 `sudo apt install ./{file_path.name}` 로 업데이트할 수 있습니다."


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
