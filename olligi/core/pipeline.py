"""End-to-End 게시 파이프라인 오케스트레이터."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from olligi.core.caption_rules import (
    derive_headline_from_folder,
    read_text_file,
    sanitize_and_validate_caption,
    select_caption_txt,
)
from olligi.core.config import AppConfig, get_work_dir
from olligi.core.models import (
    BatchLimitMode,
    CaptionRequest,
    CaptionSource,
    DriveFile,
    DriveFolder,
    JobStatus,
    MediaType,
    PipelineReport,
    QueueSort,
    TemplateSource,
)
from olligi.core.state_machine import (
    KEY_CAPTION_FILE_ID,
    KEY_IG_MEDIA_ID,
    KEY_LAST_ERROR,
    KEY_RENDERED_IDS,
    KEY_RETRY_COUNT,
    FolderStateMachine,
)
from olligi.imaging.composer import render_post_images
from olligi.imaging.normalizer import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, choose_target_aspect
from olligi.imaging.template_resolver import filter_post_media_images, resolve_template
from olligi.providers.ai_orchestrator import AIOrchestrator
from olligi.providers.base import OlligiError, TokenExpiredError, UserActionRequiredError
from olligi.providers.media_host import MediaHost, create_media_host
from olligi.storage.repositories import JobRepository, LogRepository

logger = logging.getLogger(__name__)


class PublishPipeline:
    """Google Drive 폴더 스캔 → 캡션/템플릿 → 합성 → 게시 → _완료 리네임 파이프라인."""

    def __init__(
        self,
        config: AppConfig,
        drive_client: Any,
        ai_orchestrator: AIOrchestrator,
        meta_client_factory: Any,
        job_repo: JobRepository,
        log_repo: LogRepository,
        media_host_factory: Any | None = None,
        owner_id: str = "desktop",
        s3_access_key: str | None = None,
        s3_secret_key: str | None = None,
    ) -> None:
        self.config = config
        self.drive = drive_client
        self.ai = ai_orchestrator
        self.meta_client_factory = meta_client_factory
        self.job_repo = job_repo
        self.log_repo = log_repo
        self.media_host_factory = media_host_factory
        self.owner_id = owner_id
        self.s3_access_key = s3_access_key
        self.s3_secret_key = s3_secret_key
        self.sm = FolderStateMachine(
            completed_suffix=config.drive.completed_suffix,
            ignore_suffix=config.drive.ignore_suffix,
        )

    def _ensure_root_folders(self) -> tuple[str, str, str]:
        q_id = self.config.drive.queue_folder_id
        if not q_id:
            q_id = self.drive.find_or_create_folder(self.config.drive.queue_folder_name).id
            self.config.drive.queue_folder_id = q_id

        t_id = self.config.drive.templates_folder_id
        if not t_id:
            t_id = self.drive.find_or_create_folder(self.config.drive.templates_folder_name).id
            self.config.drive.templates_folder_id = t_id

        s_id = self.config.drive.staging_folder_id
        if not s_id:
            s_id = self.drive.find_or_create_folder(self.config.drive.staging_folder_name).id
            self.config.drive.staging_folder_id = s_id
        return q_id, t_id, s_id

    def _sort_folders(self, folders: list[DriveFolder]) -> list[DriveFolder]:
        sort_mode = self.config.schedule.queue_sort
        if sort_mode == QueueSort.NAME_ASC:
            return sorted(folders, key=lambda f: f.name.lower())
        if sort_mode == QueueSort.LIFO:
            return sorted(folders, key=lambda f: f.created_time or f.name, reverse=True)
        return sorted(folders, key=lambda f: f.created_time or f.name)

    def scan_queue(self) -> list[DriveFolder]:
        """대기열 폴더를 스캔하고 리네임 누락 건을 복구한 뒤 처리 가능 폴더 목록을 반환한다."""
        queue_id, _, _ = self._ensure_root_folders()
        all_folders = self.drive.list_child_folders(queue_id)
        existing_names = {f.name for f in all_folders}
        pending: list[DriveFolder] = []

        for folder in all_folders:
            if self.sm.needs_rename_only(folder):
                new_name = self.sm.make_completed_name(folder.name, existing_names=existing_names)
                self.drive.rename_file(folder.id, new_name)
                existing_names.add(new_name)
                self.job_repo.upsert_job(
                    drive_folder_id=folder.id,
                    original_name=folder.name,
                    current_name=new_name,
                    status=JobStatus.COMPLETED.value,
                    ig_media_id=self.sm.get_ig_media_id(folder),
                    drive_created_at=folder.created_time,
                )
                self.log_repo.add("INFO", "RENAME", f"누락된 _완료 이름 변경 복구: {folder.name} -> {new_name}")
                continue

            status = self.sm.get_status(folder)
            self.job_repo.upsert_job(
                drive_folder_id=folder.id,
                original_name=folder.name,
                current_name=folder.name,
                status=status.value,
                ig_media_id=self.sm.get_ig_media_id(folder),
                retry_count=self.sm.get_retry_count(folder),
                drive_created_at=folder.created_time,
            )
            if self.sm.can_process(folder, owner=self.owner_id):
                pending.append(folder)

        return self._sort_folders(pending)

    def _sync_shared_templates(self, templates_folder_id: str, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        files: list[DriveFile] = self.drive.list_files(templates_folder_id)
        for f in files:
            ext = Path(f.name).suffix.lower()
            if ext in IMAGE_EXTENSIONS or f.name.lower() == "rules.json":
                self.drive.download_file(f.id, dest_dir / f.name)
        return dest_dir

    def _detect_media_type(self, files: list[Path]) -> tuple[MediaType, list[Path]]:
        videos = [p for p in files if p.suffix.lower() in VIDEO_EXTENSIONS]
        if videos and self.config.instagram.reels_enabled:
            return MediaType.REELS, [videos[0]]
        images = filter_post_media_images(files[0].parent) if files else []
        if not images:
            return MediaType.IMAGE, []
        if len(images) == 1:
            return MediaType.IMAGE, images
        if len(images) > 10:
            if self.config.instagram.over_ten_images_policy == "SKIP_AND_ALERT":
                raise OlligiError(f"이미지가 10장을 초과({len(images)}장)하여 정책에 따라 건너뜁니다.")
            self.log_repo.add("WARN", "SCAN", f"이미지 {len(images)}장 중 앞 10장만 캐러셀로 선택합니다.")
            images = images[:10]
        return MediaType.CAROUSEL, images

    def _build_media_host(self, staging_folder_id: str) -> MediaHost:
        if self.media_host_factory is not None:
            return self.media_host_factory(staging_folder_id)
        return create_media_host(
            config=self.config.media_hosting,
            drive_client=self.drive,
            staging_folder_id=staging_folder_id,
            s3_access_key=self.s3_access_key,
            s3_secret_key=self.s3_secret_key,
        )

    def process_folder(
        self,
        folder: DriveFolder,
        dry_run: bool = False,
        caption_override: str | None = None,
        existing_names: set[str] | None = None,
        scheduled_slot: str | None = None,
    ) -> PipelineReport:
        """단일 폴더에 대해 준비 → 합성 → 게시(또는 드라이런) → _완료 리네임을 수행한다."""
        if not self.sm.can_process(folder, owner=self.owner_id):
            return PipelineReport(
                folder_id=folder.id,
                folder_name=folder.name,
                status=self.sm.get_status(folder),
                dry_run=dry_run,
                message="이미 완료되었거나 보류/잠금 상태여서 건너뜁니다.",
            )

        _, templates_id, staging_id = self._ensure_root_folders()
        work_root = get_work_dir() / folder.id
        if work_root.exists():
            shutil.rmtree(work_root, ignore_errors=True)
        raw_dir = work_root / "raw"
        rendered_dir = work_root / "_rendered"
        shared_dir = get_work_dir() / "_shared_templates"
        raw_dir.mkdir(parents=True, exist_ok=True)
        rendered_dir.mkdir(parents=True, exist_ok=True)

        job_id = self.job_repo.upsert_job(
            drive_folder_id=folder.id,
            original_name=folder.name,
            current_name=folder.name,
            status=JobStatus.PREPARING.value,
            compose_mode=self.config.template.compose_mode.value,
            scheduled_slot=scheduled_slot,
            drive_created_at=folder.created_time,
        )

        if not dry_run:
            self.drive.update_app_properties(
                folder.id,
                self.sm.build_lock_props(JobStatus.PREPARING, owner=self.owner_id),
            )

        cleanup_handles: list[str] = []
        media_host: MediaHost | None = None
        try:
            # 1) 폴더 내 파일 다운로드
            remote_items = self.drive.list_files(folder.id)
            local_files: list[Path] = []
            for item in remote_items:
                if item.mime_type == "application/vnd.google-apps.folder":
                    if item.name.lower() == "template":
                        tpl_sub_dir = raw_dir / "template"
                        for tf in self.drive.list_files(item.id):
                            self.drive.download_file(tf.id, tpl_sub_dir / tf.name)
                    continue
                if item.name.startswith("."):
                    continue
                dest = self.drive.download_file(item.id, raw_dir / item.name)
                local_files.append(dest)

            # 2) 미디어 유형 판별
            media_type, media_paths = self._detect_media_type(local_files)
            if not media_paths:
                raise OlligiError("폴더 내에 지원되는 이미지/동영상 파일이 없습니다.")

            # 3) 캡션 확보 (.txt 우선 → 없으면 AI 생성)
            caption_source = CaptionSource.TXT_FILE
            caption_text: str
            headline = derive_headline_from_folder(folder.name)

            if caption_override and caption_override.strip():
                caption_text = sanitize_and_validate_caption(
                    caption_override,
                    fixed_hashtags=self.config.ai.fixed_hashtags,
                    footer_text=self.config.ai.footer_text,
                )
            else:
                txt_path = select_caption_txt(local_files)
                raw_txt = read_text_file(txt_path) if isinstance(txt_path, Path) else None
                if raw_txt:
                    if self.config.ai.txt_post_process == "AS_IS":
                        caption_text = sanitize_and_validate_caption(
                            raw_txt,
                            fixed_hashtags=self.config.ai.fixed_hashtags,
                            footer_text=self.config.ai.footer_text,
                        )
                        caption_source = CaptionSource.TXT_FILE
                    else:
                        req = CaptionRequest(
                            folder_name=folder.name,
                            image_paths=media_paths if media_type != MediaType.REELS else [],
                            base_text=raw_txt,
                            language=self.config.ai.language,
                            tone_prompt=self.config.ai.brand_tone,
                            fixed_hashtags=self.config.ai.fixed_hashtags,
                            footer_text=self.config.ai.footer_text,
                            post_process_mode=self.config.ai.txt_post_process,
                        )
                        res = self.ai.generate_caption(req)
                        caption_text = res.text
                        caption_source = res.provider_used
                else:
                    req = CaptionRequest(
                        folder_name=folder.name,
                        image_paths=media_paths if media_type != MediaType.REELS else [],
                        base_text=None,
                        language=self.config.ai.language,
                        tone_prompt=self.config.ai.brand_tone,
                        fixed_hashtags=self.config.ai.fixed_hashtags,
                        footer_text=self.config.ai.footer_text,
                    )
                    res = self.ai.generate_caption(req)
                    caption_text = res.text
                    caption_source = res.provider_used
                    if res.title_overlay:
                        headline = res.title_overlay
                    if self.config.drive.save_ai_caption_file and not dry_run:
                        ai_txt_path = rendered_dir / "caption_ai.txt"
                        ai_txt_path.write_text(caption_text, encoding="utf-8")
                        uploaded_txt = self.drive.upload_file(
                            ai_txt_path, folder.id, remote_name="caption_ai.txt", mime_type="text/plain"
                        )
                        self.drive.update_app_properties(
                            folder.id, {KEY_CAPTION_FILE_ID: uploaded_txt.id}
                        )

            self.log_repo.add("INFO", "CAPTION", f"캡션 준비 완료 ({caption_source.value}, {len(caption_text)}자)", job_id=job_id)

            # 4) 템플릿 자동 판단 & 이미지 합성 (릴스는 동영상 그대로 업로드)
            template_source: TemplateSource | None = None
            rendered_paths: list[Path] = []
            if media_type == MediaType.REELS:
                rendered_paths = media_paths
            else:
                self._sync_shared_templates(templates_id, shared_dir)
                aspect = choose_target_aspect(media_paths[0], self.config.template.aspect_ratio)
                tpl_match = resolve_template(
                    folder_dir=raw_dir,
                    folder_name=folder.name,
                    aspect_ratio=aspect,
                    shared_templates_dir=shared_dir,
                    ai_orchestrator=self.ai,
                    out_dir=rendered_dir,
                )
                template_source = tpl_match.source
                rendered_assets = render_post_images(
                    image_paths=media_paths,
                    template_path=tpl_match.path,
                    out_dir=rendered_dir,
                    headline=headline,
                    config=self.config.template,
                )
                rendered_paths = [a.rendered_path for a in rendered_assets]
                self.log_repo.add(
                    "INFO",
                    "COMPOSE",
                    f"템플릿 합성 완료 ({template_source.value}, {self.config.template.compose_mode.value}, {len(rendered_paths)}장)",
                    job_id=job_id,
                )

            if dry_run:
                self.job_repo.upsert_job(
                    drive_folder_id=folder.id,
                    original_name=folder.name,
                    current_name=folder.name,
                    status=JobStatus.READY.value,
                    media_type=media_type.value,
                    caption_source=caption_source.value,
                    caption_text=caption_text,
                    template_source=template_source.value if template_source else None,
                    compose_mode=self.config.template.compose_mode.value,
                )
                return PipelineReport(
                    folder_id=folder.id,
                    folder_name=folder.name,
                    status=JobStatus.READY,
                    media_type=media_type,
                    caption_source=caption_source,
                    template_source=template_source,
                    dry_run=True,
                    message="드라이런 완료 (실제 게시 생략)",
                    rendered_paths=rendered_paths,
                    caption_text=caption_text,
                )

            # 5) 임시 공개 URL 업로드 + 검증
            media_host = self._build_media_host(staging_id)
            public_urls: list[str] = []
            for p in rendered_paths:
                mime = "video/mp4" if media_type == MediaType.REELS else "image/jpeg"
                url, handle = media_host.publish_temp(p, mime_type=mime)
                public_urls.append(url)
                cleanup_handles.append(handle)

            if self.config.drive.save_rendered_backup and media_type != MediaType.REELS:
                rendered_folder = self.drive.find_or_create_folder("_rendered", parent_id=folder.id)
                backup_ids: list[str] = []
                for p in rendered_paths:
                    up = self.drive.upload_file(p, rendered_folder.id, mime_type="image/jpeg")
                    backup_ids.append(up.id)
                self.drive.update_app_properties(
                    folder.id, {KEY_RENDERED_IDS: ",".join(backup_ids)[:120]}
                )

            # 6) Meta Instagram Graph API 게시
            self.drive.update_app_properties(
                folder.id,
                self.sm.build_lock_props(JobStatus.PUBLISHING, owner=self.owner_id),
            )
            meta = self.meta_client_factory()
            if media_type == MediaType.REELS:
                pub_res = meta.publish_reels(public_urls[0], caption_text)
            elif media_type == MediaType.CAROUSEL:
                pub_res = meta.publish_carousel(public_urls, caption_text)
            else:
                pub_res = meta.publish_single_image(public_urls[0], caption_text)

            # 7) 먼저 ig_media_id 기록 (중복 게시 방지 핵심) → 이후 _완료 리네임
            now_iso = datetime.now(timezone.utc).isoformat()
            self.drive.update_app_properties(
                folder.id,
                self.sm.build_lock_props(
                    JobStatus.COMPLETED,
                    owner=self.owner_id,
                    extra={KEY_IG_MEDIA_ID: pub_res.ig_media_id, KEY_LAST_ERROR: ""},
                ),
            )
            new_name = self.sm.make_completed_name(folder.name, existing_names=existing_names)
            renamed = self.drive.rename_file(folder.id, new_name)

            self.job_repo.upsert_job(
                drive_folder_id=folder.id,
                original_name=folder.name,
                current_name=renamed,
                status=JobStatus.COMPLETED.value,
                media_type=media_type.value,
                caption_source=caption_source.value,
                caption_text=caption_text,
                template_source=template_source.value if template_source else None,
                compose_mode=self.config.template.compose_mode.value,
                ig_media_id=pub_res.ig_media_id,
                ig_permalink=pub_res.permalink,
                retry_count=0,
                scheduled_slot=scheduled_slot,
                drive_created_at=folder.created_time,
                published_at=now_iso,
            )
            self.log_repo.add(
                "INFO",
                "PUBLISH",
                f"게시 완료: {folder.name} -> {renamed} (ig_media_id={pub_res.ig_media_id})",
                job_id=job_id,
            )
            return PipelineReport(
                folder_id=folder.id,
                folder_name=folder.name,
                status=JobStatus.COMPLETED,
                media_type=media_type,
                caption_source=caption_source,
                template_source=template_source,
                ig_media_id=pub_res.ig_media_id,
                renamed_to=renamed,
                dry_run=False,
                message=f"업로드 완료: {renamed}",
                rendered_paths=rendered_paths,
                caption_text=caption_text,
            )
        except UserActionRequiredError as exc:
            self.job_repo.upsert_job(
                drive_folder_id=folder.id,
                original_name=folder.name,
                current_name=folder.name,
                status=JobStatus.PAUSED.value,
                last_error_code=exc.reason,
                last_error_message=str(exc),
            )
            if not dry_run:
                self.drive.update_app_properties(
                    folder.id,
                    self.sm.build_lock_props(
                        JobStatus.PAUSED, owner=self.owner_id, extra={KEY_LAST_ERROR: exc.reason}
                    ),
                )
            self.log_repo.add("WARN", "SAFETY", str(exc), job_id=job_id)
            raise
        except TokenExpiredError as exc:
            self.job_repo.upsert_job(
                drive_folder_id=folder.id,
                original_name=folder.name,
                current_name=folder.name,
                status=JobStatus.PAUSED.value,
                last_error_code="TOKEN_EXPIRED",
                last_error_message=str(exc),
            )
            self.log_repo.add("ERROR", "PUBLISH", str(exc), job_id=job_id)
            raise
        except Exception as exc:
            retry = self.sm.get_retry_count(folder) + 1
            err_msg = str(exc)
            self.job_repo.upsert_job(
                drive_folder_id=folder.id,
                original_name=folder.name,
                current_name=folder.name,
                status=JobStatus.FAILED.value,
                retry_count=retry,
                last_error_code=type(exc).__name__,
                last_error_message=err_msg,
            )
            if not dry_run:
                self.drive.update_app_properties(
                    folder.id,
                    self.sm.build_lock_props(
                        JobStatus.FAILED,
                        owner=self.owner_id,
                        extra={
                            KEY_RETRY_COUNT: str(retry),
                            KEY_LAST_ERROR: err_msg[:100],
                        },
                    ),
                )
                if self.config.drive.mark_failed_suffix and retry >= self.sm.max_retries:
                    if not folder.name.endswith(self.config.drive.failed_suffix):
                        self.drive.rename_file(folder.id, f"{folder.name}{self.config.drive.failed_suffix}")
            self.log_repo.add("ERROR", "PUBLISH", f"처리 실패 ({folder.name}): {err_msg}", job_id=job_id)
            return PipelineReport(
                folder_id=folder.id,
                folder_name=folder.name,
                status=JobStatus.FAILED,
                dry_run=dry_run,
                message=err_msg,
            )
        finally:
            if media_host is not None:
                for handle in cleanup_handles:
                    try:
                        media_host.cleanup(handle)
                    except Exception as exc:
                        logger.warning("임시 공개 파일 정리 실패(%s): %s", handle, exc)

    def run_scheduled_slot(
        self,
        slot_label: str | None = None,
        dry_run: bool = False,
    ) -> list[PipelineReport]:
        """스케줄 1회 실행: 설정된 batch_limit(기본 1개 / N개 / 전체)만큼 순차 게시."""
        pending = self.scan_queue()
        if not pending:
            self.log_repo.add("INFO", "SCAN", "대기 중인 폴더가 없습니다.")
            return []

        if self.config.schedule.batch_limit_mode == BatchLimitMode.ALL:
            targets = pending
        else:
            targets = pending[: self.config.schedule.batch_limit_count]

        queue_id, _, _ = self._ensure_root_folders()
        existing_names = {f.name for f in self.drive.list_child_folders(queue_id)}
        reports: list[PipelineReport] = []
        for folder in targets:
            rep = self.process_folder(
                folder,
                dry_run=dry_run,
                existing_names=existing_names,
                scheduled_slot=slot_label,
            )
            if rep.renamed_to:
                existing_names.add(rep.renamed_to)
            reports.append(rep)
        return reports
