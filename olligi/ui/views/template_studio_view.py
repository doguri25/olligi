"""템플릿 스튜디오 뷰: Mode 1/2/3 실시간 합성 미리보기."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from olligi.app_context import AppContext
from olligi.core.config import TemplateConfig, get_work_dir
from olligi.core.models import ComposeMode
from olligi.imaging.composer import render_post_images
from olligi.providers.ai_orchestrator import create_builtin_minimal_frame
from olligi.ui.icons import set_themed_icon


class TemplateStudioView(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._sample_photo: Path | None = None
        self._sample_template: Path | None = None
        self._account_watermark = ""
        theme = ctx.config.ui.theme

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        lbl = QLabel("템플릿 스튜디오 (Mode 1 / 2 / 3 미리보기)")
        lbl.setObjectName("PageTitle")
        root.addWidget(lbl)

        body = QHBoxLayout()
        controls = QVBoxLayout()
        controls.setSpacing(10)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Mode 1: PNG 프레임 + 텍스트 (기본)", ComposeMode.MODE_1.value)
        self.mode_combo.addItem("Mode 2: 카드뉴스형 레이아웃", ComposeMode.MODE_2.value)
        self.mode_combo.addItem("Mode 3: 비율 보정 + 워터마크", ComposeMode.MODE_3.value)

        self.aspect_combo = QComboBox()
        self.aspect_combo.addItems(["4:5", "1:1", "1.91:1"])

        self.headline_input = QLineEdit("오늘의 기록 · 올리기도우미 테스트")
        self.watermark_input = QLineEdit()
        self.chk_text = QCheckBox("텍스트 오버레이 표시")
        self.chk_text.setChecked(ctx.config.template.enable_text_overlay)

        btn_pick_photo = QPushButton("  샘플 사진 선택…")
        btn_pick_photo.setObjectName("SecondaryBtn")
        set_themed_icon(btn_pick_photo, "photo", "accent", theme=theme)
        btn_pick_photo.clicked.connect(self._pick_photo)
        btn_pick_tpl = QPushButton("  템플릿 PNG 선택…")
        btn_pick_tpl.setObjectName("SecondaryBtn")
        set_themed_icon(btn_pick_tpl, "studio", "accent", theme=theme)
        btn_pick_tpl.clicked.connect(self._pick_template)
        btn_preview = QPushButton("  합성 미리보기 생성")
        btn_preview.setObjectName("PrimaryBtn")
        set_themed_icon(btn_preview, "sparkles", "on_primary", theme=theme)
        btn_preview.clicked.connect(self.render_preview)

        controls.addWidget(QLabel("합성 모드"))
        controls.addWidget(self.mode_combo)
        controls.addWidget(QLabel("출력 비율"))
        controls.addWidget(self.aspect_combo)
        controls.addWidget(QLabel("헤드라인 문구"))
        controls.addWidget(self.headline_input)
        controls.addWidget(QLabel("워터마크"))
        controls.addWidget(self.watermark_input)
        controls.addWidget(self.chk_text)
        controls.addWidget(btn_pick_photo)
        controls.addWidget(btn_pick_tpl)
        controls.addWidget(btn_preview)
        controls.addStretch()

        self.preview_label = QLabel("미리보기 생성 버튼을 눌러 확인하세요.")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(380, 460)
        self.preview_label.setObjectName("PreviewBox")

        body.addLayout(controls, 1)
        body.addWidget(self.preview_label, 2)
        root.addLayout(body, 1)
        self.refresh()

    def refresh(self) -> None:
        """활성 계정이 바뀌면 워터마크 칸을 그 계정 값으로 바꾼다 (직접 고친 값은 계정이 그대로면 유지)."""
        wm = self.ctx.get_active_account().watermark_text
        if wm != self._account_watermark:
            self._account_watermark = wm
            self.watermark_input.setText(wm)

    def _pick_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "샘플 사진 선택", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if path:
            self._sample_photo = Path(path)

    def _pick_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "템플릿 선택", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            self._sample_template = Path(path)

    def _ensure_sample_photo(self, out_dir: Path) -> Path:
        if self._sample_photo and self._sample_photo.exists():
            return self._sample_photo
        p = out_dir / "sample_photo.jpg"
        img = Image.new("RGB", (1200, 1200), (99, 102, 241))
        d = ImageDraw.Draw(img)
        for y in range(1200):
            r = int(79 + (236 - 79) * (y / 1200))
            g = int(70 + (72 - 70) * (y / 1200))
            b = int(229 + (153 - 229) * (y / 1200))
            d.line([(0, y), (1200, y)], fill=(r, g, b))
        img.save(p, format="JPEG", quality=90)
        return p

    def render_preview(self) -> None:
        out_dir = get_work_dir() / "_studio_preview"
        out_dir.mkdir(parents=True, exist_ok=True)
        photo = self._ensure_sample_photo(out_dir)
        tpl = self._sample_template
        if not tpl or not tpl.exists():
            tpl = create_builtin_minimal_frame(1080, 1350, out_dir / "builtin_frame.png")

        cfg = TemplateConfig(
            compose_mode=ComposeMode(self.mode_combo.currentData()),
            aspect_ratio=self.aspect_combo.currentText(),  # type: ignore[arg-type]
            enable_text_overlay=self.chk_text.isChecked(),
            watermark_text=self.watermark_input.text().strip(),
            watermark_position=self.ctx.config.template.watermark_position,
            watermark_opacity=self.ctx.config.template.watermark_opacity,
            custom_font_path=self.ctx.config.template.custom_font_path,
        )
        try:
            assets = render_post_images([photo], tpl, out_dir, self.headline_input.text(), cfg)
        except Exception as exc:
            self.preview_label.setText(f"미리보기를 만들지 못했습니다.\n{exc}")
            return
        if assets:
            pix = QPixmap(str(assets[0].rendered_path))
            self.preview_label.setPixmap(
                pix.scaled(
                    self.preview_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
