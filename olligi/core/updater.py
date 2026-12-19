"""GitHub Releases 기반 자동 업데이트 확인, 스트리밍 다운로드 및 설치 실행기."""

from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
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
    for stale in target_dir.glob("*.part"):  # 강제 종료로 남은 오래된 임시 파일 정리 (진행 중인 다운로드는 건드리지 않음)
        try:
            if time.time() - stale.stat().st_mtime > 3600:
                stale.unlink()
        except OSError:
            pass
    # 백그라운드 다운로드와 업데이트 창 다운로드가 겹쳐도 서로의 파일을 덮어쓰지 않게 고유 임시 파일 사용
    fd, part_name = tempfile.mkstemp(prefix=f"{info.asset_name}.", suffix=".part", dir=target_dir)
    os.close(fd)
    part_path = Path(part_name)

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


WINDOWS_SILENT_ARGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-")
_EXIT_WAIT_LOOPS = 1200  # 0.5초 × 1200 = 앱 종료를 최대 10분 기다림


def current_install_target(system: str | None = None) -> Path | None:
    """설치형(PyInstaller 번들)으로 실행 중이면 교체·재실행할 앱 경로를 반환한다. 소스 실행이면 None."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    if (system or platform.system()) == "Darwin":
        return next((p for p in exe.parents if p.suffix == ".app"), None)
    return exe


def can_self_install(system: str | None = None, target: Path | None = None) -> Path | None:
    """앱이 종료 후 스스로 설치할 수 있으면 교체 대상 경로를, 아니면 None을 반환한다."""
    sys_name = system or platform.system()
    tgt = target or current_install_target(sys_name)
    if tgt is None:
        return None
    if sys_name == "Darwin" and not os.access(tgt.parent, os.W_OK):
        return None
    if sys_name not in ("Darwin", "Windows") and not shutil.which("pkexec"):
        return None
    return tgt


def _ps_quote(value: str) -> str:
    # PowerShell은 유니코드 작은따옴표(‘ ’ ‚ ‛)도 따옴표로 해석하므로 모두 두 번 겹쳐 쓴다.
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", value) + "'"


def build_install_script(
    installer: Path, pid: int, target: Path, system: str, relaunch: bool = False
) -> tuple[str, str]:
    """앱 프로세스(pid) 종료 대기 → 무인 설치 → (성공 + relaunch 시) 새 버전 실행 스크립트를 (확장자, 내용)으로 만든다."""
    if system == "Windows":
        args = ",".join(f"'{a}'" for a in WINDOWS_SILENT_ARGS)
        lines = [
            "$ErrorActionPreference = 'SilentlyContinue'",
            f"Wait-Process -Id {pid} -Timeout 600",
            f"if (Get-Process -Id {pid}) {{ exit 1 }}",
            # UAC 거부 시 Start-Process가 실패해 $p가 비고, 설치 실패 시 ExitCode가 0이 아니다.
            f"$p = Start-Process -FilePath {_ps_quote(str(installer))} -ArgumentList {args} -Wait -PassThru",
        ]
        if relaunch:
            lines.append(f"if ($p -and $p.ExitCode -eq 0) {{ Start-Process -FilePath {_ps_quote(str(target))} }}")
        return ".ps1", "\r\n".join(lines) + "\r\n"

    q = shlex.quote
    lines = [
        "#!/bin/bash",
        "n=0",
        f"while kill -0 {pid} 2>/dev/null; do",
        f'  n=$((n+1)); [ "$n" -gt {_EXIT_WAIT_LOOPS} ] && exit 1',
        "  sleep 0.5",
        "done",
        "OK=0",
    ]
    if system == "Darwin":
        # 새 번들을 옆에 복사한 뒤 교체하고, 교체 실패 시 기존 앱을 되돌려 앱이 사라지지 않게 한다.
        lines += [
            f"DMG={q(str(installer))}",
            f"TARGET={q(str(target))}",
            'MNT="$(mktemp -d /tmp/olligi_update.XXXXXX)"',
            'if hdiutil attach -nobrowse -noautoopen -quiet -mountpoint "$MNT" "$DMG"; then',
            '  SRC="$(find "$MNT" -maxdepth 1 -name "*.app" | head -n 1)"',
            '  if [ -n "$SRC" ] && rm -rf "$TARGET.new" "$TARGET.old" && ditto "$SRC" "$TARGET.new"; then',
            '    xattr -dr com.apple.quarantine "$TARGET.new" 2>/dev/null',
            '    if mv "$TARGET" "$TARGET.old"; then',
            '      if mv "$TARGET.new" "$TARGET"; then OK=1; rm -rf "$TARGET.old"; else mv "$TARGET.old" "$TARGET"; fi',
            "    fi",
            "  fi",
            '  rm -rf "$TARGET.new"',
            '  hdiutil detach -quiet "$MNT" || hdiutil detach -quiet -force "$MNT"',
            "fi",
            'rmdir "$MNT" 2>/dev/null',
        ]
        if relaunch:
            lines.append('[ "$OK" = 1 ] && open "$TARGET"')
    else:
        lines.append(f"pkexec apt-get install -y {q(str(installer))} && OK=1")
        if relaunch:
            lines.append(f'[ "$OK" = 1 ] && nohup {q(str(target))} >/dev/null 2>&1 &')
    lines.append('[ "$OK" = 1 ]')
    return ".sh", "\n".join(lines) + "\n"


def _helper_env() -> dict[str, str]:
    """설치 도우미 · 재실행 프로세스가 현재 PyInstaller 번들의 환경변수를 물려받지 않게 정리한다."""
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig is not None:
        env["LD_LIBRARY_PATH"] = orig
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    return env


def schedule_install_on_exit(
    installer: Path,
    pid: int | None = None,
    system: str | None = None,
    target: Path | None = None,
    relaunch: bool = False,
) -> bool:
    """앱이 완전히 종료되면 설치 파일을 무인 설치하는 분리 프로세스를 띄운다 (relaunch=True면 성공 후 다시 연다).

    소스 실행 · 설치 경로 쓰기 불가 · pkexec 없음 등 자가 설치가 불가능하면 False를 반환한다.
    """
    sys_name = system or platform.system()
    tgt = can_self_install(sys_name, target)
    if tgt is None or not installer.exists():
        return False

    ext, content = build_install_script(installer, pid or os.getpid(), tgt, sys_name, relaunch=relaunch)
    # 이전 도우미가 아직 대기 중일 수 있으므로 매번 새 파일에 쓴다 (실행 중 스크립트 덮어쓰기 방지).
    fd, script_name = tempfile.mkstemp(prefix="olligi_install_", suffix=ext, dir=installer.parent)
    # Windows PowerShell 5.1은 BOM 없는 UTF-8을 ANSI로 읽어 한글 설치 경로가 깨진다.
    with os.fdopen(fd, "w", encoding="utf-8-sig" if sys_name == "Windows" else "utf-8", newline="") as fh:
        fh.write(content)
    script = Path(script_name)
    devnull = subprocess.DEVNULL
    if sys_name == "Windows":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script)],
            creationflags=flags,
            close_fds=True,
            env=_helper_env(),
            stdin=devnull,
            stdout=devnull,
            stderr=devnull,
        )
    else:
        script.chmod(0o755)
        subprocess.Popen(
            ["/bin/bash", str(script)],
            start_new_session=True,
            close_fds=True,
            env=_helper_env(),
            stdin=devnull,
            stdout=devnull,
            stderr=devnull,
        )
    return True


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
