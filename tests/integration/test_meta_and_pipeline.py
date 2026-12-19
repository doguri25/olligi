"""Meta Graph API Mock 및 PublishPipeline E2E 통합 테스트."""

from pathlib import Path

import httpx
import pytest
import respx
from PIL import Image

from olligi.core.config import AppConfig
from olligi.core.models import (
    CaptionResult,
    CaptionSource,
    DriveFile,
    DriveFolder,
    JobStatus,
    MediaType,
)
from olligi.core.pipeline import PublishPipeline
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.providers.base import TokenExpiredError
from olligi.providers.meta_graph import MetaGraphClient
from olligi.storage.database import Database
from olligi.storage.repositories import JobRepository, LogRepository


class FakeDriveClient:
    def __init__(self, folders: list[DriveFolder], files_by_folder: dict[str, list[tuple[DriveFile, bytes]]]):
        self.folders = {f.id: f for f in folders}
        self.files_by_folder = files_by_folder
        self.renamed: dict[str, str] = {}
        self.uploaded: list[str] = []

    def find_or_create_folder(self, name: str, parent_id: str | None = None) -> DriveFolder:
        return DriveFolder(id=f"root_{name}", name=name)

    def list_child_folders(self, parent_id: str) -> list[DriveFolder]:
        return list(self.folders.values())

    def list_files(self, parent_id: str) -> list[DriveFile]:
        return [f for f, _ in self.files_by_folder.get(parent_id, [])]

    def download_file(self, file_id: str, dest_path: Path) -> Path:
        for items in self.files_by_folder.values():
            for f, data in items:
                if f.id == file_id:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    dest_path.write_bytes(data)
                    return dest_path
        raise FileNotFoundError(file_id)

    def upload_file(self, local_path: Path, parent_id: str, remote_name: str | None = None, mime_type: str | None = None) -> DriveFile:
        name = remote_name or local_path.name
        self.uploaded.append(name)
        return DriveFile(id=f"up_{len(self.uploaded)}", name=name, mime_type=mime_type or "application/octet-stream")

    def update_app_properties(self, file_id: str, props: dict[str, str]) -> dict[str, str]:
        f = self.folders[file_id]
        f.app_properties.update(props)
        return f.app_properties

    def rename_file(self, file_id: str, new_name: str) -> str:
        self.folders[file_id].name = new_name
        self.renamed[file_id] = new_name
        return new_name


class FakeMediaHost:
    def __init__(self):
        self.published: list[str] = []
        self.cleaned: list[str] = []

    def publish_temp(self, local_path: Path, mime_type: str = "image/jpeg") -> tuple[str, str]:
        h = f"handle_{len(self.published)}"
        self.published.append(h)
        return f"https://cdn.example.com/{h}.jpg", h

    def cleanup(self, cleanup_handle: str) -> None:
        self.cleaned.append(cleanup_handle)


class FakeTextAI:
    name = "gemini_api"

    def is_available(self) -> bool:
        return True

    def generate_caption(self, req) -> CaptionResult:
        return CaptionResult(text="AI가 작성한 멋진 캡션 #올리기도우미", provider_used=CaptionSource.GEMINI_API)


class FakeMetaClient:
    def __init__(self):
        self.calls: list[tuple[str, object]] = []

    def publish_single_image(self, url, caption):
        from olligi.core.models import PublishResult

        self.calls.append(("IMAGE", url))
        return PublishResult(ig_media_id="IG_111", media_type=MediaType.IMAGE)

    def publish_carousel(self, urls, caption):
        from olligi.core.models import PublishResult

        self.calls.append(("CAROUSEL", urls))
        return PublishResult(ig_media_id="IG_222", media_type=MediaType.CAROUSEL)

    def publish_reels(self, url, caption, cover_url=None, share_to_feed=True):
        from olligi.core.models import PublishResult

        self.calls.append(("REELS", url))
        return PublishResult(ig_media_id="IG_333", media_type=MediaType.REELS)


@respx.mock
def test_meta_graph_single_and_carousel_and_token_expired():
    base = "https://graph.facebook.com/v21.0"
    respx.post(f"{base}/123/media").mock(
        side_effect=[
            httpx.Response(200, json={"id": "c1"}),
            httpx.Response(200, json={"id": "c2"}),
            httpx.Response(200, json={"id": "c3"}),
            httpx.Response(200, json={"id": "parent"}),
        ]
    )
    respx.get(f"{base}/c1").mock(return_value=httpx.Response(200, json={"status_code": "FINISHED"}))
    respx.get(f"{base}/c2").mock(return_value=httpx.Response(200, json={"status_code": "FINISHED"}))
    respx.get(f"{base}/c3").mock(return_value=httpx.Response(200, json={"status_code": "FINISHED"}))
    respx.get(f"{base}/parent").mock(return_value=httpx.Response(200, json={"status_code": "FINISHED"}))
    respx.post(f"{base}/123/media_publish").mock(return_value=httpx.Response(200, json={"id": "ig_999"}))
    respx.get(f"{base}/ig_999").mock(return_value=httpx.Response(200, json={"permalink": "https://instagram.com/p/abc"}))

    client = MetaGraphClient(access_token="tok", ig_user_id="123", sleep_fn=lambda _: None)
    r1 = client.publish_single_image("https://cdn.example.com/1.jpg", "hello")
    assert r1.ig_media_id == "ig_999" and r1.media_type == MediaType.IMAGE

    r2 = client.publish_carousel(["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"], "car")
    assert r2.ig_media_id == "ig_999" and r2.media_type == MediaType.CAROUSEL

    respx.get(f"{base}/123").mock(
        return_value=httpx.Response(400, json={"error": {"code": 190, "message": "Session expired"}})
    )
    with pytest.raises(TokenExpiredError):
        client.verify_account()


def test_pipeline_carousel_ai_caption_rename_and_dedupe(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OLLIGI_HOME", str(tmp_path / "home"))
    img_path = tmp_path / "raw.jpg"
    Image.new("RGB", (1000, 1200), (120, 80, 190)).save(img_path)
    img_bytes = img_path.read_bytes()

    f1 = DriveFolder(id="fld1", name="2026-12-19_첫게시물", created_time="2026-12-19T01:00:00Z")
    f2 = DriveFolder(id="fld2", name="2026-12-19_두번째", created_time="2026-12-19T02:00:00Z")
    drive = FakeDriveClient(
        folders=[f1, f2],
        files_by_folder={
            "fld1": [
                (DriveFile(id="i1", name="01.jpg", mime_type="image/jpeg"), img_bytes),
                (DriveFile(id="i2", name="02.jpg", mime_type="image/jpeg"), img_bytes),
            ],
            "fld2": [
                (DriveFile(id="i3", name="01.jpg", mime_type="image/jpeg"), img_bytes),
                (DriveFile(id="t1", name="caption.txt", mime_type="text/plain"), "직접 작성 캡션".encode("utf-8")),
            ],
        },
    )
    host = FakeMediaHost()
    meta = FakeMetaClient()
    cfg = AppConfig()
    db = Database(tmp_path / "home" / "olligi.db")
    ai = AIOrchestrator(
        text_providers={"gemini_api": FakeTextAI()},
        image_providers={},
        text_order=["gemini_api"],
        image_order=[],
    )
    pipeline = PublishPipeline(
        config=cfg,
        drive_client=drive,
        ai_orchestrator=ai,
        meta_client_factory=lambda: meta,
        job_repo=JobRepository(db),
        log_repo=LogRepository(db),
        media_host_factory=lambda _: host,
    )

    # 기본 1회당 1개 FIFO 처리 → f1만 게시, AI 캡션 생성, 캐러셀 2장, _완료 리네임, 임시 호스팅 정리
    reports = pipeline.run_scheduled_slot(slot_label="12:00")
    assert len(reports) == 1
    assert reports[0].status == JobStatus.COMPLETED
    assert reports[0].media_type == MediaType.CAROUSEL
    assert reports[0].caption_source == CaptionSource.GEMINI_API
    assert drive.renamed["fld1"] == "2026-12-19_첫게시물_완료"
    assert "caption_ai.txt" in drive.uploaded
    assert len(host.published) == 2 and len(host.cleaned) == 2

    # 2회차 실행 → f2만 게시 (.txt 원문 사용)
    reports2 = pipeline.run_scheduled_slot(slot_label="18:00")
    assert len(reports2) == 1
    assert reports2[0].folder_id == "fld2"
    assert reports2[0].caption_source == CaptionSource.TXT_FILE
    assert drive.renamed["fld2"] == "2026-12-19_두번째_완료"

    # 3회차 실행 → 모두 _완료라 중복 게시 0건
    assert pipeline.run_scheduled_slot(slot_label="21:00") == []
