"""Google Drive API v3 클라이언트 래퍼 (폴더 감시, appProperties 락, _완료 리네임, 임시 공개)."""

from __future__ import annotations

import io
import json
import mimetypes
from pathlib import Path
from typing import Any, Callable

from olligi.core.models import DriveFile, DriveFolder
from olligi.providers.base import ProviderUnavailableError

DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
OAUTH_TIMEOUT_SECONDS = 300


def parse_client_config(text: str) -> str | None:
    """Google Cloud에서 받은 '데스크톱 앱' OAuth 클라이언트 JSON이면 그대로 돌려주고, 아니면 None."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    info = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(info, dict) or not info.get("client_id") or not info.get("client_secret"):
        return None
    return json.dumps(data)


def find_client_secret_json(dirs: list[Path] | None = None) -> Path | None:
    """다운로드 폴더에서 가장 최근에 받은 데스크톱 OAuth 클라이언트 JSON(client_secret*.json)을 찾는다."""
    if dirs is None:
        dirs = [Path.home() / "Downloads"]
    found = [p for d in dirs if d.is_dir() for p in d.glob("client_secret*.json") if p.is_file()]
    for path in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            if parse_client_config(path.read_text(encoding="utf-8-sig")):
                return path
        except (OSError, UnicodeDecodeError):
            continue
    return None


class GoogleDriveClient:
    """Google Drive v3 REST SDK 래퍼."""

    def __init__(self, client_config_json: str | None = None, token_json: str | None = None) -> None:
        self.client_config_json = client_config_json
        self.token_json = token_json
        self._service: Any = None
        self.auth_failed = False

    def is_configured(self) -> bool:
        return bool(self.token_json)

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service
        if not self.token_json:
            raise ProviderUnavailableError("Google Drive OAuth 인증 토큰이 없습니다. 초기 설정을 완료하세요.")
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise ProviderUnavailableError(f"Google API SDK 로드 실패: {exc}") from exc

        info = json.loads(self.token_json)
        creds = Credentials.from_authorized_user_info(info, DRIVE_SCOPES)
        if creds.expired and creds.refresh_token:
            self._guard_auth(lambda: creds.refresh(Request()))
            self.token_json = creds.to_json()
        self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def _guard_auth(self, call: Callable[[], Any]) -> Any:
        """로그인이 만료 · 해제된 경우의 SDK 예외를 다시 연결하라는 안내로 바꾼다."""
        from google.auth.exceptions import RefreshError

        try:
            result = call()
        except RefreshError as exc:
            self.auth_failed = True
            raise ProviderUnavailableError(
                "Google Drive 로그인이 만료되었거나 해제되었습니다. "
                "설정의 Google Drive 탭에서 다시 연결해 주세요."
            ) from exc
        self.auth_failed = False
        return result

    def _run(self, request: Any, retries: int = 3) -> Any:
        """API 요청 실행. 생성 요청은 재시도하면 중복될 수 있어 retries=0으로 부른다."""
        return self._guard_auth(lambda: request.execute(num_retries=retries))

    def run_oauth_login(self, client_config_json: str, timeout_seconds: int | None = OAUTH_TIMEOUT_SECONDS) -> str:
        """로컬 브라우저 OAuth Desktop 인증을 수행하고 token JSON 문자열을 반환한다."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        client_info = json.loads(client_config_json)
        flow = InstalledAppFlow.from_client_config(client_info, DRIVE_SCOPES)
        creds = flow.run_local_server(
            port=0,
            open_browser=True,
            timeout_seconds=timeout_seconds,
            # 거부(access_denied) 응답에도 같은 문구가 표시되므로 결과는 앱에서 안내한다
            success_message="인증 응답을 받았습니다. 올리기도우미로 돌아가 결과를 확인하세요. 이 창은 닫아도 됩니다.",
            prompt="consent",  # 다시 연결해도 refresh token을 항상 받도록
        )
        self.client_config_json = client_config_json
        self.token_json = creds.to_json()
        self._service = None
        self.auth_failed = False
        return self.token_json

    def find_or_create_folder(self, name: str, parent_id: str | None = None) -> DriveFolder:
        svc = self._get_service()
        safe_name = name.replace("\\", "\\\\").replace("'", "\\'")
        q_parts = [f"name = '{safe_name}'", f"mimeType = '{DRIVE_FOLDER_MIME}'", "trashed = false"]
        if parent_id:
            q_parts.append(f"'{parent_id}' in parents")
        res = self._run(
            svc.files()
            .list(q=" and ".join(q_parts), fields="files(id, name, createdTime, modifiedTime, appProperties)", pageSize=10)
        )
        files = res.get("files", [])
        if files:
            f = files[0]
            return DriveFolder(
                id=f["id"],
                name=f["name"],
                created_time=f.get("createdTime", ""),
                modified_time=f.get("modifiedTime", ""),
                app_properties=f.get("appProperties", {}) or {},
            )
        meta: dict[str, Any] = {"name": name, "mimeType": DRIVE_FOLDER_MIME}
        if parent_id:
            meta["parents"] = [parent_id]
        created = self._run(
            svc.files()
            .create(body=meta, fields="id, name, createdTime, modifiedTime, appProperties"),
            retries=0,
        )
        return DriveFolder(
            id=created["id"],
            name=created["name"],
            created_time=created.get("createdTime", ""),
            modified_time=created.get("modifiedTime", ""),
            app_properties=created.get("appProperties", {}) or {},
        )

    def list_child_folders(self, parent_id: str) -> list[DriveFolder]:
        svc = self._get_service()
        q = f"'{parent_id}' in parents and mimeType = '{DRIVE_FOLDER_MIME}' and trashed = false"
        folders: list[DriveFolder] = []
        page_token: str | None = None
        while True:
            res = self._run(
                svc.files()
                .list(
                    q=q,
                    fields="nextPageToken, files(id, name, createdTime, modifiedTime, appProperties)",
                    pageSize=100,
                    pageToken=page_token,
                )
            )
            for f in res.get("files", []):
                folders.append(
                    DriveFolder(
                        id=f["id"],
                        name=f["name"],
                        created_time=f.get("createdTime", ""),
                        modified_time=f.get("modifiedTime", ""),
                        app_properties=f.get("appProperties", {}) or {},
                    )
                )
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return folders

    def list_files(self, parent_id: str) -> list[DriveFile]:
        svc = self._get_service()
        q = f"'{parent_id}' in parents and trashed = false"
        items: list[DriveFile] = []
        page_token: str | None = None
        while True:
            res = self._run(
                svc.files()
                .list(
                    q=q,
                    fields="nextPageToken, files(id, name, mimeType, size, createdTime, modifiedTime, parents)",
                    pageSize=100,
                    pageToken=page_token,
                )
            )
            for f in res.get("files", []):
                items.append(
                    DriveFile(
                        id=f["id"],
                        name=f["name"],
                        mime_type=f.get("mimeType", ""),
                        size=int(f.get("size", 0) or 0),
                        created_time=f.get("createdTime", ""),
                        modified_time=f.get("modifiedTime", ""),
                        parents=f.get("parents", []) or [],
                    )
                )
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return items

    def download_file(self, file_id: str, dest_path: Path) -> Path:
        from googleapiclient.http import MediaIoBaseDownload

        svc = self._get_service()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        request = svc.files().get_media(fileId=file_id)
        with io.FileIO(str(dest_path), "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = self._guard_auth(lambda: downloader.next_chunk(num_retries=3))
        return dest_path

    def upload_file(
        self,
        local_path: Path,
        parent_id: str,
        remote_name: str | None = None,
        mime_type: str | None = None,
    ) -> DriveFile:
        from googleapiclient.http import MediaFileUpload

        svc = self._get_service()
        name = remote_name or local_path.name
        mime = mime_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
        media = MediaFileUpload(str(local_path), mimetype=mime, resumable=True)
        meta = {"name": name, "parents": [parent_id]}
        f = self._run(
            svc.files()
            .create(body=meta, media_body=media, fields="id, name, mimeType, size, createdTime, modifiedTime, parents"),
            retries=0,
        )
        return DriveFile(
            id=f["id"],
            name=f["name"],
            mime_type=f.get("mimeType", mime),
            size=int(f.get("size", 0) or 0),
            created_time=f.get("createdTime", ""),
            modified_time=f.get("modifiedTime", ""),
            parents=f.get("parents", []) or [],
        )

    def update_app_properties(self, file_id: str, props: dict[str, str]) -> dict[str, str]:
        svc = self._get_service()
        res = self._run(
            svc.files()
            .update(fileId=file_id, body={"appProperties": props}, fields="id, appProperties")
        )
        return res.get("appProperties", {}) or {}

    def rename_file(self, file_id: str, new_name: str) -> str:
        svc = self._get_service()
        res = self._run(svc.files().update(fileId=file_id, body={"name": new_name}, fields="id, name"))
        return res.get("name", new_name)

    def grant_anyone_reader(self, file_id: str) -> str:
        svc = self._get_service()
        res = self._run(
            svc.permissions()
            .create(fileId=file_id, body={"type": "anyone", "role": "reader"}, fields="id"),
            retries=0,
        )
        return str(res["id"])

    def revoke_anyone_permissions(self, file_id: str) -> None:
        svc = self._get_service()
        try:
            perms = self._run(svc.permissions().list(fileId=file_id, fields="permissions(id, type)"))
            for p in perms.get("permissions", []):
                if p.get("type") == "anyone":
                    self._run(svc.permissions().delete(fileId=file_id, permissionId=p["id"]))
        except Exception:
            pass

    def delete_file(self, file_id: str) -> None:
        svc = self._get_service()
        try:
            self._run(svc.files().delete(fileId=file_id))
        except Exception:
            pass
