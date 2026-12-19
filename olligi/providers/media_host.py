"""Instagram Graph API용 임시 공개 미디어 호스팅 (Drive 기본 / S3·R2·GCS HMAC 선택)."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlparse

import httpx

from olligi.core.config import MediaHostingConfig
from olligi.core.models import HostingStrategy
from olligi.providers.base import MediaHostError


def verify_public_media_url(url: str, expect_prefix: str = "image/", timeout: float = 15.0) -> None:
    """Meta 서버 전달 전 실제 HTTPS 응답 코드와 Content-Type을 검증한다."""
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            resp = client.head(url)
            if resp.status_code >= 400 or not resp.headers.get("content-type", "").lower().startswith(expect_prefix):
                # 일부 서버는 HEAD를 제한하므로 Range GET으로 재확인
                resp = client.get(url, headers={"Range": "bytes=0-1023"})
            ctype = resp.headers.get("content-type", "").lower()
            if resp.status_code >= 400:
                raise MediaHostError(f"공개 미디어 URL 응답 오류 (HTTP {resp.status_code}): {url}")
            if not ctype.startswith(expect_prefix):
                raise MediaHostError(
                    f"공개 미디어 URL이 {expect_prefix}가 아닌 '{ctype}'를 반환했습니다: {url}"
                )
    except MediaHostError:
        raise
    except Exception as exc:
        raise MediaHostError(f"공개 미디어 URL 검증 실패: {exc}") from exc


class MediaHost(Protocol):
    def publish_temp(self, local_path: Path, mime_type: str = "image/jpeg") -> tuple[str, str]:
        """(public_url, cleanup_handle) 반환."""
        ...

    def cleanup(self, cleanup_handle: str) -> None: ...


class DriveTempPublicHost:
    """Google Drive 임시 공개 파일 + lh3.googleusercontent.com 직접 링크(이미지는 w1080)."""

    def __init__(self, drive_client: object, staging_folder_id: str, verify_url: bool = True) -> None:
        self.drive = drive_client
        self.staging_folder_id = staging_folder_id
        self.verify_url = verify_url

    def publish_temp(self, local_path: Path, mime_type: str = "image/jpeg") -> tuple[str, str]:
        uploaded = self.drive.upload_file(  # type: ignore[attr-defined]
            local_path=local_path,
            parent_id=self.staging_folder_id,
            mime_type=mime_type,
        )
        self.drive.grant_anyone_reader(uploaded.id)  # type: ignore[attr-defined]
        if mime_type.startswith("video/"):
            url = f"https://drive.google.com/uc?export=download&confirm=t&id={uploaded.id}"
            expect = "video/"
        else:
            url = f"https://lh3.googleusercontent.com/d/{uploaded.id}=w1080"
            expect = "image/"
        if self.verify_url:
            verify_public_media_url(url, expect_prefix=expect)
        return url, uploaded.id

    def cleanup(self, cleanup_handle: str) -> None:
        if not cleanup_handle:
            return
        self.drive.revoke_anyone_permissions(cleanup_handle)  # type: ignore[attr-defined]
        self.drive.delete_file(cleanup_handle)  # type: ignore[attr-defined]


def _sign_hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_sigv4_headers(
    method: str,
    url: str,
    payload: bytes,
    access_key: str,
    secret_key: str,
    region: str = "auto",
    service: str = "s3",
    content_type: str | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """boto3 없이 순수 표준 라이브러리로 AWS SigV4 서명 헤더를 생성한다 (R2 / S3 / GCS HMAC 호환)."""
    dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = dt.strftime("%Y%m%d")

    parsed = urlparse(url)
    host = parsed.netloc
    canonical_uri = quote(parsed.path or "/", safe="/-_.~")
    canonical_querystring = parsed.query
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers_to_sign = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_to_sign["content-type"] = content_type

    sorted_keys = sorted(headers_to_sign.keys())
    canonical_headers = "".join(f"{k}:{headers_to_sign[k].strip()}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)
    canonical_request = "\n".join(
        [method.upper(), canonical_uri, canonical_querystring, canonical_headers, signed_headers, payload_hash]
    )

    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _sign_hmac(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign_hmac(k_date, region)
    k_service = _sign_hmac(k_region, service)
    k_signing = _sign_hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out = {
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    if content_type:
        out["Content-Type"] = content_type
    return out


class S3CompatibleTempHost:
    """Cloudflare R2 / AWS S3 / GCS HMAC 호환 임시 공개 버킷 업로더."""

    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        public_base_url: str,
        region: str = "auto",
        prefix: str = "olligi-temp",
        verify_url: bool = True,
    ) -> None:
        self.endpoint_url = endpoint_url.rstrip("/")
        self.bucket = bucket
        self.access_key = access_key
        self.secret_key = secret_key
        self.public_base_url = public_base_url.rstrip("/")
        self.region = region or "auto"
        self.prefix = prefix.strip("/")
        self.verify_url = verify_url

    def _object_url(self, key: str) -> str:
        return f"{self.endpoint_url}/{self.bucket}/{key}"

    def publish_temp(self, local_path: Path, mime_type: str = "image/jpeg") -> tuple[str, str]:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        key = f"{self.prefix}/{ts}_{local_path.name}" if self.prefix else f"{ts}_{local_path.name}"
        payload = local_path.read_bytes()
        put_url = self._object_url(key)
        headers = build_sigv4_headers(
            method="PUT",
            url=put_url,
            payload=payload,
            access_key=self.access_key,
            secret_key=self.secret_key,
            region=self.region,
            content_type=mime_type,
        )
        resp = httpx.put(put_url, content=payload, headers=headers, timeout=60.0)
        if resp.status_code >= 300:
            raise MediaHostError(f"S3 호환 스토리지 업로드 실패 (HTTP {resp.status_code}): {resp.text[:200]}")
        public_url = f"{self.public_base_url}/{key}"
        if self.verify_url:
            verify_public_media_url(public_url, expect_prefix=mime_type.split("/")[0] + "/")
        return public_url, key

    def cleanup(self, cleanup_handle: str) -> None:
        if not cleanup_handle:
            return
        del_url = self._object_url(cleanup_handle)
        headers = build_sigv4_headers(
            method="DELETE",
            url=del_url,
            payload=b"",
            access_key=self.access_key,
            secret_key=self.secret_key,
            region=self.region,
        )
        try:
            httpx.delete(del_url, headers=headers, timeout=30.0)
        except Exception:
            pass


def create_media_host(
    config: MediaHostingConfig,
    drive_client: object | None,
    staging_folder_id: str,
    s3_access_key: str | None = None,
    s3_secret_key: str | None = None,
) -> MediaHost:
    if config.strategy == HostingStrategy.S3_COMPATIBLE and s3_access_key and s3_secret_key:
        if not (config.s3_endpoint_url and config.s3_bucket and config.s3_public_base_url):
            raise MediaHostError("S3 호환 호스팅 설정(endpoint, bucket, public_base_url)이 불완전합니다.")
        return S3CompatibleTempHost(
            endpoint_url=config.s3_endpoint_url,
            bucket=config.s3_bucket,
            access_key=s3_access_key,
            secret_key=s3_secret_key,
            public_base_url=config.s3_public_base_url,
            region=config.s3_region,
            prefix=config.s3_prefix,
            verify_url=config.verify_public_url,
        )
    if drive_client is None:
        raise MediaHostError("Google Drive 클라이언트가 초기화되지 않았습니다.")
    return DriveTempPublicHost(
        drive_client=drive_client,
        staging_folder_id=staging_folder_id,
        verify_url=config.verify_public_url,
    )
