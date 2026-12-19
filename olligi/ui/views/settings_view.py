"""설정 뷰: 스케줄, 게시물 유형(릴스 토글), 템플릿 모드, AI/Keyring, Chrome, GAS, 호스팅."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.models import BatchLimitMode, ChromeMode, ComposeMode, HostingStrategy, QueueSort
from olligi.storage.secrets import (
    CLAUDE_API_KEY,
    GAS_HMAC_SECRET,
    GEMINI_API_KEY,
    META_APP_ID,
    META_APP_SECRET,
    META_IG_USER_ID,
    META_LONG_LIVED_TOKEN,
    S3_ACCESS_KEY_ID,
    S3_SECRET_ACCESS_KEY,
)


class SettingsView(QWidget):
    settings_saved = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        top = QHBoxLayout()
        lbl = QLabel("설정")
        lbl.setStyleSheet("font-size:20px;font-weight:700;")
        top.addWidget(lbl)
        top.addStretch()
        btn_save = QPushButton("설정 저장")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self._save)
        top.addWidget(btn_save)
        root.addLayout(top)

        tabs = QTabWidget()
        tabs.addTab(self._build_schedule_tab(), "스케줄 · 큐")
        tabs.addTab(self._build_media_tab(), "게시물 · 템플릿")
        tabs.addTab(self._build_ai_tab(), "AI · 캡션")
        tabs.addTab(self._build_drive_tab(), "Google Drive")
        tabs.addTab(self._build_integration_tab(), "Meta · GAS · Chrome · 호스팅")
        root.addWidget(tabs, 1)

    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        cfg = self.ctx.config.schedule
        self.chk_sched_enabled = QCheckBox("자동 예약 실행 활성화")
        self.chk_sched_enabled.setChecked(cfg.enabled)
        self.ed_times = QLineEdit(",".join(cfg.times))
        self.ed_tz = QLineEdit(cfg.timezone)
        self.cb_batch_mode = QComboBox()
        self.cb_batch_mode.addItem("지정 개수만 업로드 (기본 1개)", BatchLimitMode.COUNT.value)
        self.cb_batch_mode.addItem("대기 폴더 전체 일괄 업로드", BatchLimitMode.ALL.value)
        self.cb_batch_mode.setCurrentIndex(0 if cfg.batch_limit_mode == BatchLimitMode.COUNT else 1)
        self.sp_batch_count = QSpinBox()
        self.sp_batch_count.setRange(1, 50)
        self.sp_batch_count.setValue(cfg.batch_limit_count)
        self.cb_sort = QComboBox()
        self.cb_sort.addItem("생성순 오래된 폴더 우선 (FIFO)", QueueSort.FIFO.value)
        self.cb_sort.addItem("이름 오름차순", QueueSort.NAME_ASC.value)
        self.cb_sort.addItem("최신순 (LIFO)", QueueSort.LIFO.value)
        idx = self.cb_sort.findData(cfg.queue_sort.value)
        self.cb_sort.setCurrentIndex(max(0, idx))
        self.sp_prepare = QSpinBox()
        self.sp_prepare.setRange(0, 60)
        self.sp_prepare.setValue(cfg.prepare_minutes_before)
        f.addRow("", self.chk_sched_enabled)
        f.addRow("실행 시간 (쉼표 구분)", self.ed_times)
        f.addRow("타임존", self.ed_tz)
        f.addRow("1회 실행 업로드 방식", self.cb_batch_mode)
        f.addRow("1회 실행 업로드 개수", self.sp_batch_count)
        f.addRow("큐 정렬 기준", self.cb_sort)
        f.addRow("사전 준비 시각 (분 전)", self.sp_prepare)
        return w

    def _build_media_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        ig = self.ctx.config.instagram
        tpl = self.ctx.config.template
        self.chk_reels = QCheckBox("릴스(MP4/MOV 동영상) 업로드 허용")
        self.chk_reels.setChecked(ig.reels_enabled)
        self.cb_over10 = QComboBox()
        self.cb_over10.addItem("앞 10장만 사용 + 경고", "TRUNCATE_TO_10")
        self.cb_over10.addItem("건너뛰고 알림", "SKIP_AND_ALERT")
        self.cb_over10.setCurrentIndex(0 if ig.over_ten_images_policy == "TRUNCATE_TO_10" else 1)

        self.cb_compose = QComboBox()
        self.cb_compose.addItem("Mode 1: PNG 프레임 + 텍스트 (기본)", ComposeMode.MODE_1.value)
        self.cb_compose.addItem("Mode 2: 카드뉴스형 레이아웃", ComposeMode.MODE_2.value)
        self.cb_compose.addItem("Mode 3: 비율 보정 + 워터마크", ComposeMode.MODE_3.value)
        self.cb_compose.setCurrentIndex(max(0, self.cb_compose.findData(tpl.compose_mode.value)))

        self.cb_aspect = QComboBox()
        self.cb_aspect.addItems(["4:5", "1:1", "1.91:1", "AUTO"])
        self.cb_aspect.setCurrentText(tpl.aspect_ratio)
        self.chk_overlay = QCheckBox("텍스트 오버레이 합성")
        self.chk_overlay.setChecked(tpl.enable_text_overlay)
        self.ed_watermark = QLineEdit(tpl.watermark_text)
        self.sp_opacity = QDoubleSpinBox()
        self.sp_opacity.setRange(0.0, 1.0)
        self.sp_opacity.setSingleStep(0.05)
        self.sp_opacity.setValue(tpl.watermark_opacity)

        f.addRow("게시물 유형", self.chk_reels)
        f.addRow("캐러셀 10장 초과 시", self.cb_over10)
        f.addRow("템플릿 합성 모드", self.cb_compose)
        f.addRow("출력 비율", self.cb_aspect)
        f.addRow("", self.chk_overlay)
        f.addRow("워터마크 텍스트", self.ed_watermark)
        f.addRow("워터마크 투명도", self.sp_opacity)
        return w

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        ai = self.ctx.config.ai
        self.ed_text_order = QLineEdit(",".join(ai.text_provider_order))
        self.ed_brand_tone = QLineEdit(ai.brand_tone)
        self.ed_fixed_tags = QLineEdit(",".join(ai.fixed_hashtags))
        self.cb_txt_post = QComboBox()
        self.cb_txt_post.addItem("원문 그대로 사용 (기본)", "AS_IS")
        self.cb_txt_post.addItem("AI 해시태그 보강", "ENRICH_HASHTAGS")
        self.cb_txt_post.addItem("AI 톤앤매너 다듬기", "REWRITE_TONE")
        self.cb_txt_post.setCurrentIndex(max(0, self.cb_txt_post.findData(ai.txt_post_process)))

        self.ed_gemini_key = QLineEdit()
        self.ed_gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_gemini_key.setPlaceholderText("비어두면 기존 저장값 유지 (미등록 시 Chrome Gemini 웹 사용)")
        self.ed_claude_key = QLineEdit()
        self.ed_claude_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_claude_key.setPlaceholderText("비어두면 기존 저장값 유지 (미등록 시 Chrome Claude 웹 사용)")

        f.addRow("텍스트 AI 우선순위", self.ed_text_order)
        f.addRow(".txt 파일 처리 방식", self.cb_txt_post)
        f.addRow("브랜드 톤/지침", self.ed_brand_tone)
        f.addRow("고정 해시태그 (쉼표 구분)", self.ed_fixed_tags)
        f.addRow("Gemini API 키 (Keyring)", self.ed_gemini_key)
        f.addRow("Claude API 키 (Keyring)", self.ed_claude_key)
        return w

    def _build_drive_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        d = self.ctx.config.drive
        self.ed_queue_name = QLineEdit(d.queue_folder_name)
        self.ed_queue_id = QLineEdit(d.queue_folder_id)
        self.ed_tpl_name = QLineEdit(d.templates_folder_name)
        self.ed_tpl_id = QLineEdit(d.templates_folder_id)
        self.ed_done_suffix = QLineEdit(d.completed_suffix)
        self.ed_ignore_suffix = QLineEdit(d.ignore_suffix)
        self.chk_fail_suffix = QCheckBox("3회 실패 시 _오류 접미사 붙이기")
        self.chk_fail_suffix.setChecked(d.mark_failed_suffix)
        self.chk_backup_rendered = QCheckBox("합성 결과(_rendered/) 백업 저장")
        self.chk_backup_rendered.setChecked(d.save_rendered_backup)

        f.addRow("대기열 폴더명", self.ed_queue_name)
        f.addRow("대기열 폴더 ID (선택)", self.ed_queue_id)
        f.addRow("공용 템플릿 폴더명", self.ed_tpl_name)
        f.addRow("공용 템플릿 폴더 ID (선택)", self.ed_tpl_id)
        f.addRow("완료 접미사", self.ed_done_suffix)
        f.addRow("보류(무시) 접미사", self.ed_ignore_suffix)
        f.addRow("", self.chk_fail_suffix)
        f.addRow("", self.chk_backup_rendered)
        return w

    def _build_integration_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.ed_ig_user = QLineEdit(self.ctx.config.instagram.target_username)
        self.ed_meta_token = QLineEdit()
        self.ed_meta_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_meta_token.setPlaceholderText("Long-Lived Access Token (Keyring 저장)")
        self.ed_meta_ig_id = QLineEdit(self.ctx.secrets.get(META_IG_USER_ID) or "")
        self.ed_meta_app_id = QLineEdit(self.ctx.secrets.get(META_APP_ID) or "")
        self.ed_meta_secret = QLineEdit()
        self.ed_meta_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_meta_secret.setPlaceholderText("Meta App Secret (토큰 갱신용, Keyring 저장)")

        self.ed_gas_url = QLineEdit(self.ctx.config.gas.web_app_url)
        self.ed_gas_secret = QLineEdit()
        self.ed_gas_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_gas_secret.setPlaceholderText("GAS HMAC 시크릿 (Keyring 저장)")

        self.cb_chrome_mode = QComboBox()
        self.cb_chrome_mode.addItem("전용 Chrome 프로필 (권장)", ChromeMode.DEDICATED_PROFILE.value)
        self.cb_chrome_mode.addItem("기존 디버깅 포트 연결", ChromeMode.ATTACH_PORT.value)
        self.cb_chrome_mode.setCurrentIndex(
            0 if self.ctx.config.chrome.mode == ChromeMode.DEDICATED_PROFILE else 1
        )
        self.sp_chrome_port = QSpinBox()
        self.sp_chrome_port.setRange(1024, 65535)
        self.sp_chrome_port.setValue(self.ctx.config.chrome.debug_port)

        self.cb_host = QComboBox()
        self.cb_host.addItem("Google Drive 임시 공개 (기본)", HostingStrategy.DRIVE_TEMP_PUBLIC.value)
        self.cb_host.addItem("S3/R2/GCS 호환 버킷 (고신뢰)", HostingStrategy.S3_COMPATIBLE.value)
        self.cb_host.setCurrentIndex(
            0 if self.ctx.config.media_hosting.strategy == HostingStrategy.DRIVE_TEMP_PUBLIC else 1
        )
        self.ed_s3_endpoint = QLineEdit(self.ctx.config.media_hosting.s3_endpoint_url)
        self.ed_s3_bucket = QLineEdit(self.ctx.config.media_hosting.s3_bucket)
        self.ed_s3_public = QLineEdit(self.ctx.config.media_hosting.s3_public_base_url)
        self.ed_s3_ak = QLineEdit()
        self.ed_s3_ak.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_s3_sk = QLineEdit()
        self.ed_s3_sk.setEchoMode(QLineEdit.EchoMode.Password)

        f.addRow("인스타그램 계정명", self.ed_ig_user)
        f.addRow("Instagram User ID", self.ed_meta_ig_id)
        f.addRow("Meta Long-Lived Token", self.ed_meta_token)
        f.addRow("Meta App ID", self.ed_meta_app_id)
        f.addRow("Meta App Secret", self.ed_meta_secret)
        f.addRow("GAS Web App URL", self.ed_gas_url)
        f.addRow("GAS HMAC Secret", self.ed_gas_secret)
        f.addRow("Chrome 연결 모드", self.cb_chrome_mode)
        f.addRow("Chrome 디버깅 포트", self.sp_chrome_port)
        f.addRow("임시 미디어 호스팅", self.cb_host)
        f.addRow("S3 Endpoint URL", self.ed_s3_endpoint)
        f.addRow("S3 Bucket", self.ed_s3_bucket)
        f.addRow("S3 Public Base URL", self.ed_s3_public)
        f.addRow("S3 Access Key (Keyring)", self.ed_s3_ak)
        f.addRow("S3 Secret Key (Keyring)", self.ed_s3_sk)
        return w

    def _save(self) -> None:
        cfg = self.ctx.config
        cfg.schedule.enabled = self.chk_sched_enabled.isChecked()
        cfg.schedule.times = [t.strip() for t in self.ed_times.text().split(",") if t.strip()]
        cfg.schedule.timezone = self.ed_tz.text().strip() or "Asia/Seoul"
        cfg.schedule.batch_limit_mode = BatchLimitMode(self.cb_batch_mode.currentData())
        cfg.schedule.batch_limit_count = self.sp_batch_count.value()
        cfg.schedule.queue_sort = QueueSort(self.cb_sort.currentData())
        cfg.schedule.prepare_minutes_before = self.sp_prepare.value()

        cfg.instagram.target_username = self.ed_ig_user.text().strip().lstrip("@") or "eueuruaa"
        cfg.instagram.reels_enabled = self.chk_reels.isChecked()
        cfg.instagram.over_ten_images_policy = self.cb_over10.currentData()

        cfg.template.compose_mode = ComposeMode(self.cb_compose.currentData())
        cfg.template.aspect_ratio = self.cb_aspect.currentText()  # type: ignore[assignment]
        cfg.template.enable_text_overlay = self.chk_overlay.isChecked()
        cfg.template.watermark_text = self.ed_watermark.text().strip()
        cfg.template.watermark_opacity = float(self.sp_opacity.value())

        cfg.ai.text_provider_order = [p.strip() for p in self.ed_text_order.text().split(",") if p.strip()]
        cfg.ai.txt_post_process = self.cb_txt_post.currentData()
        cfg.ai.brand_tone = self.ed_brand_tone.text().strip()
        cfg.ai.fixed_hashtags = [t.strip() for t in self.ed_fixed_tags.text().split(",") if t.strip()]

        cfg.drive.queue_folder_name = self.ed_queue_name.text().strip() or "올리기도우미_대기열"
        cfg.drive.queue_folder_id = self.ed_queue_id.text().strip()
        cfg.drive.templates_folder_name = self.ed_tpl_name.text().strip() or "올리기도우미_템플릿"
        cfg.drive.templates_folder_id = self.ed_tpl_id.text().strip()
        cfg.drive.completed_suffix = self.ed_done_suffix.text().strip() or "_완료"
        cfg.drive.ignore_suffix = self.ed_ignore_suffix.text().strip() or "_보류"
        cfg.drive.mark_failed_suffix = self.chk_fail_suffix.isChecked()
        cfg.drive.save_rendered_backup = self.chk_backup_rendered.isChecked()

        cfg.gas.web_app_url = self.ed_gas_url.text().strip()
        cfg.chrome.mode = ChromeMode(self.cb_chrome_mode.currentData())
        cfg.chrome.debug_port = self.sp_chrome_port.value()

        cfg.media_hosting.strategy = HostingStrategy(self.cb_host.currentData())
        cfg.media_hosting.s3_endpoint_url = self.ed_s3_endpoint.text().strip()
        cfg.media_hosting.s3_bucket = self.ed_s3_bucket.text().strip()
        cfg.media_hosting.s3_public_base_url = self.ed_s3_public.text().strip()

        # Keyring 저장 (빈 비밀번호 필드는 기존값 유지)
        if self.ed_gemini_key.text().strip():
            self.ctx.secrets.set(GEMINI_API_KEY, self.ed_gemini_key.text().strip())
            self.ed_gemini_key.clear()
        if self.ed_claude_key.text().strip():
            self.ctx.secrets.set(CLAUDE_API_KEY, self.ed_claude_key.text().strip())
            self.ed_claude_key.clear()
        if self.ed_meta_token.text().strip():
            self.ctx.secrets.set(META_LONG_LIVED_TOKEN, self.ed_meta_token.text().strip())
            self.ed_meta_token.clear()
        if self.ed_meta_ig_id.text().strip():
            self.ctx.secrets.set(META_IG_USER_ID, self.ed_meta_ig_id.text().strip())
        if self.ed_meta_app_id.text().strip():
            self.ctx.secrets.set(META_APP_ID, self.ed_meta_app_id.text().strip())
        if self.ed_meta_secret.text().strip():
            self.ctx.secrets.set(META_APP_SECRET, self.ed_meta_secret.text().strip())
            self.ed_meta_secret.clear()
        if self.ed_gas_secret.text().strip():
            self.ctx.secrets.set(GAS_HMAC_SECRET, self.ed_gas_secret.text().strip())
            self.ed_gas_secret.clear()
        if self.ed_s3_ak.text().strip():
            self.ctx.secrets.set(S3_ACCESS_KEY_ID, self.ed_s3_ak.text().strip())
            self.ed_s3_ak.clear()
        if self.ed_s3_sk.text().strip():
            self.ctx.secrets.set(S3_SECRET_ACCESS_KEY, self.ed_s3_sk.text().strip())
            self.ed_s3_sk.clear()

        self.ctx.save_config()
        self.settings_saved.emit()
        QMessageBox.information(self, "저장 완료", "설정이 저장되고 스케줄러에 반영되었습니다.")
