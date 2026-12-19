# TECH_SPEC: 올리기도우미 (Olligi) 기술 설계 문서

| 항목 | 내용 |
|---|---|
| **문서 버전** | v1.0 |
| **작성일** | 2026-12-19 |
| **연계 문서** | [PRD.md](file:///Users/doguri/project/olligi/PRD.md) |
| **대상 계정** | `@eueuruaa` (Instagram Professional + Facebook Page) |
| **런타임** | Python 3.12+ (Desktop App) / Google Apps Script V8 Runtime (Cloud Companion) |

---

## 1. 시스템 아키텍처 개요

### 1.0 v1.2.0 기술 확장 요약 (2026-12-19)
- **다중 계정 격리**: `AccountProfile` + `SecretStore.get_account_secret()` (`acc:{id}:*`, `default` 계정은 기존 글로벌 키 호환 fallback) + `direct_posts.account_id` 자동 마이그레이션(`ALTER TABLE`).
- **3-Way Meta 연동 (`olligi/providers/meta_oauth.py`, `AccountConnectDialog`)**: `parse_meta_credentials_blob()` 파서, `resolve_meta_accounts_from_token()` 장기 토큰 교환 및 `discover_all_ig_accounts()`, `MetaOAuthLocalFlow` 루프백 `ThreadingHTTPServer` + CSRF `state` 검증, `MetaSetupAssistant.capture_token_from_graph_explorer()`.

### 1.0 v1.1.0 기술 확장 요약 (2026-12-19)
- **브라우저 이중 엔진 (`ChromeManager`)**: `ChromeMode.BUILTIN_CHROMIUM` 추가. 런타임 내장 Chromium 설치는 `playwright._impl._driver.compute_driver_executable()`로 `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD`를 제거하고 `PLAYWRIGHT_BROWSERS_PATH=~/.olligi/browsers`에 설치하며, 실행 시 `launch_persistent_context` 또는 CDP attach로 동작.
- **직접 예약 게시 (`direct_posts`)**: SQLite `direct_posts` 테이블 + `DirectPostRepository` + `PublishPipeline.publish_direct_post()` + `CronManager.schedule_direct_post()` (`DateTrigger`, 정기 `reload()` 시 보존).
- **스튜디오 UI/UX (`styles.py`, `compose_view.py`)**: 라이트/다크 디자인 토큰(`get_stylesheet`), `PhotoDropList`, 인스타그램 피드 미리보기 카드, `SettingsView` 시간 슬롯 및 요일 토글 컨트롤.

### 1.1 전체 컴포넌트 아키텍처

```mermaid
flowchart LR
    subgraph Desktop["올리기도우미 (Olligi) Desktop App (Python 3.12 + PySide6)"]
        UI["PySide6 UI & System Tray"]
        SCHED["APScheduler (12:00 / 18:00 / 21:00)"]
        ORCH["Pipeline Orchestrator & State Machine"]
        AI["AI Orchestrator (API / Web Fallback)"]
        IMG["Image Engine (Pillow / Mode 1-3)"]
        CDP["Chrome CDP Controller (Playwright)"]
        DB[("SQLite (jobs / logs / cache)")]
        KR[("OS Keyring (Secrets & Tokens)")]
    end

    subgraph Browser["Local Google Chrome"]
        PROF["Persistent Profile or Debug Port"]
    end

    subgraph Cloud["External Cloud Services"]
        GDRIVE["Google Drive (Queue / Templates)"]
        GAS["Google Apps Script (Lock / Backup Trigger / Web App)"]
        META["Meta Instagram Graph API"]
        GEM["Google Gemini API"]
        CLD["Anthropic Claude API"]
        OBJ["Optional Temp Hosting (R2 / GCS / S3)"]
    end

    UI --> ORCH
    UI --> SCHED
    SCHED --> ORCH
    ORCH --> DB
    ORCH --> KR
    ORCH --> AI
    ORCH --> IMG
    ORCH --> GDRIVE
    ORCH --> GAS
    ORCH --> META
    ORCH -. "Optional" .-> OBJ

    AI --> GEM
    AI --> CLD
    AI -. "Key Missing / Fallback" .-> CDP
    ORCH -. "Onboarding / Token Refresh" .-> CDP

    CDP --> PROF
    PROF -. "gemini.google.com / claude.ai" .-> GEM
    PROF -. "Meta Developers / GAS UI" .-> META
    GAS --> GDRIVE
    GAS --> META
    META -. "HTTPS Media Fetch" .-> GDRIVE
    META -. "HTTPS Media Fetch" .-> OBJ
```

### 1.2 시퀀스 1: 일일 12/18/21시 하이브리드 게시 파이프라인

```mermaid
sequenceDiagram
    participant S as Scheduler (Local / GAS)
    participant D as Google Drive
    participant L as Local App (AI & Image)
    participant G as GAS Web App / Trigger
    participant M as Meta Graph API

    Note over S,D: T-15분 사전 준비 (로컬 앱 온라인 시)
    L->>D: PENDING 폴더 스캔 (FIFO 1개)
    L->>D: appProperties lock 설정 (PREPARING, TTL 10m)
    L->>D: 이미지 및 .txt 다운로드
    alt .txt 없음
        L->>L: AI Orchestrator (Gemini/Claude API 또는 Chrome Web)
        L->>D: caption_ai.txt 업로드
    end
    L->>L: 템플릿 탐색(폴더→공용→AI) 및 합성(Mode 1/2/3)
    L->>D: _rendered/ 결과 JPEG 업로드 & 임시 공개 준비
    L->>D: appProperties 상태 = READY (rendered_ids, caption)

    Note over S,M: 정각 12:00 / 18:00 / 21:00 게시 실행
    S->>G: 게시 요청 또는 GAS 보정 트리거 진입
    G->>G: LockService.getScriptLock() 획득
    G->>D: appProperties 확인 (ig_media_id 미존재 검증)
    G->>D: 상태 = PUBLISHING
    alt 단일 이미지
        G->>M: POST /{ig_user_id}/media (image_url, caption)
    else 캐러셀 (2~10장)
        loop 각 이미지
            G->>M: POST /{ig_user_id}/media (is_carousel_item=true)
        end
        G->>M: POST /{ig_user_id}/media (media_type=CAROUSEL, children)
    end
    G->>M: GET /{container_id}?fields=status_code (FINISHED 폴링)
    G->>M: POST /{ig_user_id}/media_publish (creation_id)
    M-->>G: ig_media_id 반환
    G->>D: 임시 공개 권한 회수/정리
    G->>D: appProperties (COMPLETED, ig_media_id) & 폴더명 '_완료' 변경
    G-->>L: 결과 응답 (로컬 SQLite 기록 & OS 알림)
```

> **PC 전원 OFF 시나리오**: 사용자가 사전에 로컬 앱으로 `READY`까지 준비해 둔 폴더는 PC가 꺼져 있어도 GAS 트리거가 단독으로 `PUBLISHING → COMPLETED(_완료)`까지 완료합니다. `.txt`가 이미 있고 공용 템플릿을 쓰거나 GAS에 API 키를 연동한 경우에도 GAS가 직접 캡션 생성·게시를 수행할 수 있습니다(합성 없는 원본/간이 모드 또는 사전 렌더링 파일 사용).

### 1.3 시퀀스 2: 초기 설정 및 60일 Long-Lived Token 갱신 플로우

```mermaid
sequenceDiagram
    participant U as User
    participant A as 올리기도우미 (Olligi) Desktop App
    participant C as Chrome CDP (Playwright)
    participant MF as Meta for Developers
    participant GS as script.google.com (GAS)
    participant KR as OS Keyring

    U->>A: 초기 설정 마법사 / 토큰 갱신 시작
    A->>C: 전용 Chrome 프로필 연결 (connect_over_cdp)
    C->>MF: developers.facebook.com 접속
    alt 로그인 필요 / 2FA / CAPTCHA 감지
        C-->>A: PAUSED_USER_ACTION 이벤트
        A-->>U: OS 알림 "Chrome 창에서 인증을 완료한 뒤 계속을 눌러주세요"
        U->>C: 직접 로그인/인증 완료
        U->>A: "계속 진행" 클릭
    end
    C->>MF: Graph API Explorer / 앱 설정 화면 이동
    U->>MF: 필수 권한 승인 및 단기 토큰 발급 확인
    C-->>A: 단기 토큰 & App ID 수집 (또는 사용자 붙여넣기 보조)
    A->>MF: GET /oauth/access_token (fb_exchange_token → 60일 장기 토큰)
    A->>MF: GET /me/accounts → Page ID → instagram_business_account ID 검증(@eueuruaa)
    A->>KR: 장기 토큰, App Secret, IG User ID 안전 저장
    A->>GS: GAS Web App 배포 및 Script Properties 동기화
    A-->>U: 연동 완료 및 만료 예정일(D-60) 표시
```

---

## 2. 기술 스택 선정 및 근거

| 영역 | 기술 스택 | 선정 근거 |
|---|---|---|
| **언어 / 런타임** | Python 3.12+ | AI SDK, 이미지 처리(Pillow/OpenCV), Playwright, 크로스 플랫폼 패키징 생태계 우수 |
| **데스크톱 UI** | PySide6 (Qt 6) | macOS Apple Silicon 네이티브 지원, 시스템 트레이, 고DPI, LGPL 라이선스 친화성 |
| **브라우저 제어** | Playwright (`playwright.sync_api`) + 시스템 Chrome CDP | 별도 브라우저(~400MB) 번들 없이 로그인된 Chrome 직접 제어, 안정적 대기/이벤트 API |
| **이미지 처리** | Pillow + `pillow-heif` + (선택) OpenCV | EXIF 보정, RGBA 알파 합성, 한글 TrueType 렌더링, HEIC 입력 지원, 경량 |
| **Mode 2 레이아웃 보조** | Pillow 레이아웃 엔진 (또는 로컬 Chrome HTML→PNG 스크린샷) | 복잡한 카드뉴스 타이포그래피·그림자·줄바꿈을 CSS 기반으로 고품질 렌더링 가능 |
| **스케줄러** | APScheduler 3.x (`BackgroundScheduler`) | cron/시간대(`ZoneInfo("Asia/Seoul")`) 정밀 지원, missed-run 유예(`misfire_grace_time`) |
| **로컬 저장소** | SQLite 3 (WAL 모드) | 단일 파일 무설치 DB, 동시성 안전, 트랜잭션 기반 작업 이력 관리 |
| **보안 자격증명** | `keyring` | macOS Keychain / Windows Credential Manager / Linux Secret Service(`libsecret`) 추상화 |
| **Google 연동** | `google-api-python-client`, `google-auth-oauthlib` | Drive v3 API 공식 SDK (`appProperties`, 파일 업로드/리네임, 권한 제어) |
| **AI SDK** | `google-genai`, `anthropic` | Gemini / Claude 최신 공식 Python SDK (텍스트 + 멀티모달 이미지 입력 + Gemini 이미지 생성) |
| **HTTP 클라이언트** | `httpx` | 동기/비동기, 타임아웃·리트라이 제어, Meta Graph API 및 GAS Web App 통신 |
| **클라우드 보조** | Google Apps Script (V8 Runtime) | 무서버·무료 유지비로 Google Drive/Meta API 연동, `LockService` 제공 |

---

## 3. 프로젝트 디렉터리 구조

```text
olligi/
├── PRD.md
├── TECH_SPEC.md
├── pyproject.toml
├── requirements.txt
├── olligi/
│   ├── main.py                      # 앱 진입점 (단일 인스턴스 락 + QApplication)
│   ├── app_context.py               # DI 컨테이너 (설정/DB/Keyring/Provider 주입)
│   ├── core/
│   │   ├── config.py                # config.json Pydantic 스키마 및 마이그레이션
│   │   ├── models.py                # Job, Asset, TemplateMatch, PublishResult DTO
│   │   ├── state_machine.py         # 폴더 상태 전이 및 멱등성 가드
│   │   ├── pipeline.py              # End-to-End 파이프라인 오케스트레이터
│   │   └── caption_rules.py         # .txt 탐색, 인코딩 감지, 2200자/해시태그30 검증
│   ├── scheduler/
│   │   └── cron_manager.py          # APScheduler 12/18/21시 + T-15분 사전 준비
│   ├── providers/
│   │   ├── base.py                  # BaseTextProvider / BaseImageProvider Protocol
│   │   ├── ai_orchestrator.py       # API 우선 → Chrome Web Fallback 체인
│   │   ├── gemini_api.py            # google-genai 텍스트/멀티모달/이미지 생성
│   │   ├── claude_api.py            # anthropic 텍스트/멀티모달
│   │   ├── drive_client.py          # Google Drive v3 래퍼 (appProperties 락 포함)
│   │   ├── gas_client.py            # GAS Web App HMAC 호출 클라이언트
│   │   ├── meta_graph.py            # Instagram Graph API (IMAGE/CAROUSEL/REELS)
│   │   └── media_host.py            # 임시 공개 URL 전략 (Drive/GAS/R2-GCS-S3)
│   ├── browser/
│   │   ├── chrome_manager.py        # OS별 Chrome 경로 탐지, 전용 프로필/CDP 연결
│   │   ├── safety_guard.py          # CAPTCHA / 2FA / 로그인 만료 감지기
│   │   ├── selectors.json           # Gemini/Claude 웹, Meta, GAS 외부 셀렉터 정의
│   │   ├── gemini_web.py            # gemini.google.com 자동화 어댑터
│   │   ├── claude_web.py            # claude.ai 자동화 어댑터
│   │   ├── meta_setup.py            # Meta Developers 초기 설정 & 토큰 갱신 보조
│   │   └── gas_deploy.py            # script.google.com 프로젝트 배포 보조
│   ├── imaging/
│   │   ├── normalizer.py            # EXIF 보정, sRGB 변환, 비율 크롭/패딩, JPEG 압축
│   │   ├── template_resolver.py     # 3단계 템플릿 탐색 엔진
│   │   ├── composer_mode1.py        # PNG 프레임/오버레이 + 텍스트 합성 (기본)
│   │   ├── composer_mode2.py        # 카드뉴스 레이아웃 합성 (HTML→PNG / Pillow)
│   │   ├── composer_mode3.py        # 비율 보정 + 워터마크 단순 합성
│   │   └── fonts/                   # 내장 한글 무료 폰트 (Pretendard / Noto Sans KR)
│   ├── storage/
│   │   ├── database.py              # SQLite 초기화, WAL 설정, 마이그레이션
│   │   ├── repositories.py          # Job/Log/Template CRUD
│   │   └── secrets.py               # keyring 래퍼 + 로그 마스킹 필터
│   └── ui/
│       ├── main_window.py           # 사이드바 네비게이션 메인 창
│       ├── tray.py                  # 시스템 트레이 아이콘 및 메뉴
│       ├── wizard/                  # 초기 설정 4단계 마법사
│       └── views/
│           ├── dashboard_view.py
│           ├── queue_view.py
│           ├── template_studio_view.py
│           ├── logs_view.py
│           └── settings_view.py
├── gas/
│   ├── appsscript.json              # 매니페스트 (timezone: Asia/Seoul, OAuth scopes)
│   ├── Code.gs                      # 진입점 (doGet, doPost, runScheduledPublish)
│   ├── DriveManager.gs              # 폴더 스캔, _완료 리네임, appProperties 락
│   ├── InstagramPublisher.gs        # Graph API 호출 및 컨테이너 상태 폴링
│   ├── LockManager.gs               # LockService + 분산 락 TTL 검증
│   └── CaptionFallback.gs           # PC 오프라인 시 GAS 내 Gemini/Claude API 호출(선택)
├── packaging/
│   ├── macos/                       # PyInstaller spec, create-dmg 스크립트, LaunchAgent plist
│   ├── windows/                     # PyInstaller spec, Inno Setup .iss
│   └── debian/                      # control, postinst, .desktop, systemd user unit
└── tests/
    ├── unit/
    ├── integration/
    └── fixtures/
```

---

## 4. 핵심 서브시스템 상세 설계

### 4.1 폴더 상태 머신 및 분산 중복 방지 (멱등성)

#### 상태 전이 규칙
```text
PENDING ──► PREPARING ──► READY ──► PUBLISHING ──► COMPLETED (폴더명 += "_완료")
   ▲            │           │            │
   │            ▼           ▼            ▼
   └──────── FAILED ◄───────┴────────────┘  (retry_count < 3 일 때 재시도)
                                            (retry_count >= 3 시 수동 개입 대기)
```

#### Drive `appProperties` 분산 락 스키마
Google Drive 폴더의 `appProperties`(앱 전용 숨김 메타데이터, 최대 124바이트/키-값, 총 100쌍)에 다음 키를 저장하여 로컬 앱과 GAS 간 중복 실행을 차단합니다.

| 키 | 예시 값 | 용도 |
|---|---|---|
| `olligi_status` | `READY` | `PENDING` / `PREPARING` / `READY` / `PUBLISHING` / `COMPLETED` / `FAILED` |
| `olligi_owner` | `desktop-mac` 또는 `gas` | 현재 락 소유자 식별 |
| `olligi_lock_until` | `2026-12-19T12:10:00+09:00` | ISO8601 락 만료 시각 (기본 TTL 10분, 크래시 복구용) |
| `olligi_ig_media_id` | `18012345678901234` | **핵심 멱등성 키**: 이미 값이 존재하면 절대 재게시 금지 |
| `olligi_retry_count` | `1` | 실패 재시도 누적 횟수 |
| `olligi_last_error` | `RATE_LIMIT_429` | 최근 오류 코드 요약 |
| `olligi_rendered_ids` | `id1,id2,id3` | `READY` 상태의 합성 완료 파일 ID 목록 |

> **안전 가드**: 폴더명에 이미 `_완료`가 포함되어 있거나 `olligi_ig_media_id`가 존재하면 즉시 스킵합니다. 리네임(`폴더명 → 폴더명_완료`) API 호출이 네트워크 오류로 실패해도 `olligi_ig_media_id`가 먼저 기록되어 있으면 다음 스캔에서는 재게시 없이 리네임만 재시도합니다.

---

### 4.2 AI Orchestrator 계층

#### 추상 인터페이스 (`olligi/providers/base.py`)
```python
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

@dataclass
class CaptionRequest:
    folder_name: str
    image_paths: list[Path]
    base_text: str | None
    language: str
    tone_prompt: str
    fixed_hashtags: list[str]
    max_length: int = 2200

@dataclass
class CaptionResult:
    text: str
    provider_used: str   # "gemini_api" | "claude_api" | "gemini_web" | "claude_web"
    title_overlay: str | None = None  # Mode 1/2 합성용 짧은 헤드라인

class BaseTextProvider(Protocol):
    name: str
    def is_available(self) -> bool: ...
    def generate_caption(self, req: CaptionRequest) -> CaptionResult: ...

class BaseImageProvider(Protocol):
    name: str
    def is_available(self) -> bool: ...
    def generate_template(self, prompt: str, width: int, height: int, out_path: Path) -> Path: ...
```

#### 폴백 체인 동작
1. **캡션 생성 체인** (사용자 설정 순서 기준, 기본 예시):
   - `gemini_api` (키 존재 시) → `claude_api` (키 존재 시) → `gemini_web` (Chrome CDP) → `claude_web` (Chrome CDP)
   - Claude를 주 프로바이더로 선택하면 `claude_api → gemini_api → claude_web → gemini_web` 순서로 자동 재배치.
2. **템플릿 이미지 생성 체인**:
   - `gemini_api` (Imagen / Gemini Image 생성 모델) → `gemini_web` (Chrome Gemini 웹 이미지 생성)
   - 둘 다 불가 시 내장 기본 미니멀 PNG 프레임으로 안전 폴백 + 경고 로그.
3. **캡션 후처리 검증 (`caption_rules.py`)**:
   - 마크다운 기호(`**`, `##`) 제거, 따옴표 감싸기 제거.
   - 해시태그 개수 집계(정규식 `#[\w가-힣]+`) → 30개 초과 시 뒤에서부터 절단.
   - 총 글자 수 2,200자 초과 시 문장 경계에서 안전 절단(고정 꼬리말/필수 해시태그는 우선 보존).
4. **웹 자동화 안전 중단 (`safety_guard.py`)**:
   - 각 웹 요청 전/후 URL 및 DOM 키워드 검사:
     - 로그인 리다이렉트(`accounts.google.com`, `claude.ai/login`, `facebook.com/login`)
     - 봇 검증/CAPTCHA(`iframe[src*="recaptcha"]`, `cf-turnstile`, `challenge`, `Verify you are human`)
     - 2FA/보안 확인 화면
   - 감지 즉시 `UserActionRequiredError` 예외를 발생시켜 **자동화를 일시 정지**하고, Chrome 창을 전면 표시하며 OS 알림을 발송. 절대 우회 시도를 하지 않음.
   - 모든 DOM 셀렉터는 `olligi/browser/selectors.json`으로 외부화하여 웹 UI 변경 시 앱 재빌드 없이 갱신 가능.

---

### 4.3 템플릿 자동 판단 및 이미지 합성 파이프라인

#### 3단계 탐색 알고리즘 (의사코드)
```python
def resolve_template(folder_dir: Path, folder_name: str, aspect: str,
                     shared_templates_dir: Path, ai_provider: BaseImageProvider) -> TemplateMatch:
    # 1순위: 게시물 폴더 내 전용 템플릿
    for name in ("template.png", "template.jpg", "template.jpeg", "overlay.png"):
        p = folder_dir / name
        if p.exists():
            return TemplateMatch(path=p, source="FOLDER")
    sub = folder_dir / "template"
    if sub.is_dir():
        imgs = sorted_images(sub)
        if imgs:
            return TemplateMatch(path=imgs[0], source="FOLDER")

    # 2순위: 공용 템플릿 폴더 (올리기도우미_템플릿)
    rules_path = shared_templates_dir / "rules.json"
    if rules_path.exists():
        for rule in load_json(rules_path).get("keyword_rules", []):
            if any(kw in folder_name for kw in rule["keywords"]):
                cand = shared_templates_dir / rule["file"]
                if cand.exists():
                    return TemplateMatch(path=cand, source="SHARED_RULE")

    ratio_key = aspect.replace(":", "x")  # "4x5", "1x1", "1.91x1"
    for cand in sorted_images(shared_templates_dir):
        if f"default_frame_{ratio_key}" in cand.stem:
            return TemplateMatch(path=cand, source="SHARED_DEFAULT")
    shared_all = sorted_images(shared_templates_dir)
    if shared_all:
        return TemplateMatch(path=shared_all[0], source="SHARED_FALLBACK")

    # 3순위: AI 생성 (없으면 내장 기본 프레임)
    w, h = ASPECT_DIMENSIONS[aspect]
    out = folder_dir / "_rendered" / "template_ai.png"
    generated = ai_provider.generate_template(build_template_prompt(folder_name, aspect), w, h, out)
    return TemplateMatch(path=generated, source="AI_GENERATED")
```

#### 이미지 정규화 (`normalizer.py`)
1. `pillow-heif` 등록으로 iPhone `.HEIC` 사진도 투명하게 로드.
2. `ImageOps.exif_transpose()`로 모바일 회전 메타데이터 보정.
3. ICC 프로파일을 `sRGB`로 변환, JPEG 저장을 위해 `RGB` 모드 통일.
4. Instagram 권장 해상도:
   - `4:5` (기본 세로형): `1080 × 1350`
   - `1:1` (정사각형): `1080 × 1080`
   - `1.91:1` (가로형): `1080 × 566`
   - 캐러셀의 경우 **1번째 이미지 비율**에 나머지 슬라이드 비율을 통일하여 크롭 왜곡 방지.
5. JPEG 품질 `92` → 파일 크기 > 8MB일 경우 품질을 `85 → 78 → 70` 단계로 자동 축소.

#### 3가지 합성 모드 구현
| 모드 | 상태 | 구현 방식 |
|---|---|---|
| **Mode 1: PNG 프레임/오버레이 + 텍스트 합성** | 기본값 (`P0`) | 리사이즈된 원본 이미지 위에 RGBA 투명 PNG 프레임 알파 합성(`Image.alpha_composite`). 설정된 안전 영역에 제목/브랜드명/워터마크를 내장 한글 TTF(`Pretendard`/`NotoSansKR`)로 자동 줄바꿈 + 그림자/가독성 스크림 처리 후 저장. |
| **Mode 2: 카드뉴스형 레이아웃** | 설정 전환 (`P1`) | HTML/CSS 템플릿에 배경 템플릿 이미지, 둥근 모서리 원본 사진, 슬라이드 번호(`1/5`), AI 핵심 문구를 바인딩한 뒤 Playwright 헤드리스(로컬 Chrome 오프스크린 페이지)로 `1080×1350` PNG 스크린샷 렌더링 → JPEG 변환. |
| **Mode 3: 비율 보정 + 워터마크/프레임 단순 합성** | 설정 전환 (`P1`) | 원본 구도를 보존하는 가우시안 블러 배경 패딩(또는 단색 패딩/센터 크롭)으로 1:1·4:5 캔버스에 맞춘 뒤 코너 워터마크(투명도 조절) 및 얇은 테두리만 오버레이. |

---

### 4.4 Meta Instagram Graph API & 이미지 퍼블릭 호스팅 전략

#### 핵심 제약: Instagram Graph API의 `image_url` 요구사항
Meta Graph API(`POST /{ig-user-id}/media`)는 로컬 파일 멀티파트 업로드를 지원하지 않으며, **Meta 서버가 인증 없이 직접 다운로드할 수 있는 공개 HTTPS URL(`Content-Type: image/jpeg`)** 만 허용합니다.

#### Google Drive 직접 링크의 함정과 해결 방안
| 방식 | 장점 | 한계 / 함정 | 채택 여부 |
|---|---|---|---|
| `drive.google.com/uc?export=download&id=...` | 구현 단순 | 리다이렉트 체인, 대용량/반복 요청 시 바이러스 스캔 HTML 경고 반환 → Meta 오류(`9004 / media could not be fetched`) 빈발 | **비채택** |
| **Drive 임시 공개 (`anyoneWithLink`) + `https://lh3.googleusercontent.com/d/{fileId}=w1080`** | 별도 클라우드 비용 0원, 직접 JPEG 반환 | 비공식 엔드포인트 특성상 가끔 캐시/지연 변동 가능. 게시 직후 권한 회수 필수 | **기본안 (P0)** + 게시 전 `GET Content-Type: image/jpeg` 검증 |
| **GAS Web App 바이너리 프록시** | Drive 권한을 공개하지 않고도 제어 가능 | GAS `doGet`은 Google redirect(`script.googleusercontent.com`)를 거치고 바이너리 대역폭 제한이 있어 Meta 크롤러가 거부할 위험 존재 | 보조/테스트용 |
| **임시 객체 스토리지 (Cloudflare R2 / GCS / AWS S3)** | 99.99% 안정성, 즉시 JPEG 반환, 24시간 Lifecycle 자동 삭제 | 외부 계정/버킷 설정 필요 | **고신뢰 선택 옵션 (P1/P2)** |

> **임시 공개 파일 수명주기 (기본안)**:
> 1. 합성 완료된 `_rendered/*.jpg`를 `올리기도우미_임시게시/`(게시 직전 임시 폴더)에 업로드하거나 해당 파일에 한해 `role: reader, type: anyone` 권한 부여.
> 2. Meta 서버에 URL을 전달하기 직전, 로컬/GAS에서 실제 HTTP `GET`(또는 범위 요청)으로 `200 OK` 및 `Content-Type: image/*` 여부를 검증.
> 3. `media_publish` 성공(`ig_media_id` 확보) 또는 최종 실패 확정 직후 **즉시 `anyone` 권한 삭제(또는 Staging 파일 삭제)**.

#### Graph API 호출 명세 (`v21.0+` 기준, 버전 설정 외부화)
- **단일 이미지 (`IMAGE`)**
  1. `POST https://graph.facebook.com/{api_version}/{ig_user_id}/media`
     - params: `image_url`, `caption`, `access_token`
  2. `GET /{container_id}?fields=status_code,status` → `FINISHED` 대기 (최대 60초, 3초 간격)
  3. `POST /{ig_user_id}/media_publish` (`creation_id={container_id}`)
- **캐러셀 (`CAROUSEL`, 2~10장)**
  1. 각 이미지마다 `POST /{ig_user_id}/media` (`image_url`, `is_carousel_item=true`, `access_token`) → `child_ids[]` 수집
  2. 부모 컨테이너 생성: `POST /{ig_user_id}/media` (`media_type=CAROUSEL`, `children=id1,id2,...`, `caption`, `access_token`)
  3. 부모 컨테이너 `status_code == FINISHED` 폴링 (최대 90초)
  4. `POST /{ig_user_id}/media_publish` (`creation_id={parent_id}`)
- **릴스 (`REELS`, 설정 토글 시 활성)**
  1. `POST /{ig_user_id}/media` (`media_type=REELS`, `video_url`, `caption`, 선택 `cover_url`, `share_to_feed=true`)
  2. 인코딩 폴링 (`FINISHED`까지 최대 5분, 5~10초 간격)
  3. `POST /{ig_user_id}/media_publish`

#### Meta API 에러 코드별 처리 정책
| 코드 / HTTP | 의미 | 대응 |
|---|---|---|
| `190` | Access Token 만료/무효 | 재시도 중단, 즉시 `TOKEN_EXPIRED` 알림 및 Chrome 토큰 갱신 안내 |
| `4`, `17`, `32`, `613` / HTTP `429` | API Rate Limit | 지수 백오프 (60s → 180s → 600s) 최대 3회 |
| `9004`, `9007`, `2207001` | 미디어 URL fetch 실패 / 포맷 오류 | URL 재검증 후 15초 대기 재시도, 실패 시 `_rendered` JPEG 재업로드 후 1회 추가 시도 |
| HTTP `5xx` / 네트워크 타임아웃 | 일시 장애 | 지수 백오프 (10s → 30s → 90s) 최대 3회 |
| `25`, `10` | 권한 부족 | 재시도 중단, Meta 개발자 앱 권한 확인 안내 |

---

### 4.5 Google Apps Script (GAS) 모듈 설계

#### GAS 시간 기반 트리거 오차 대응 (중요 제약)
Google Apps Script의 `ScriptApp.newTrigger(...).atHour(12).everyDays(1)` 트리거는 **정각이 아니라 해당 시간대(예: 12:00~13:00) 중 무작위 시점**에 실행됩니다.

- **하이브리드 해결 아키텍처**
  1. **기본(정각 실행)**: 로컬 데스크톱 앱의 `APScheduler`가 정확히 **12:00:00, 18:00:00, 21:00:00 (KST)**에 파이프라인을 트리거.
  2. **클라우드 보정/백업**: GAS에는 `everyMinutes(15)` 트리거를 등록하고, 현재 KST 시각이 스케줄 윈도우(`12:05~12:45`, `18:05~18:45`, `21:05~21:45`)에 속하면서 **해당 슬롯에 게시 완료 기록이 없을 때만**(`last_slot_key` 확인) 클라우드에서 대신 게시 실행.
  - 이를 통해 PC가 켜져 있으면 정각에 발행되고, PC가 꺼져 있어도 최대 15~30분 내에 빠짐없이 발행되며, 중복 게시는 `LockService` + `appProperties`로 원천 차단됩니다.

#### GAS Web App 엔드포인트 (`Code.gs`)
- 모든 요청은 `X-Olligi-Signature` (HMAC-SHA256, `body + timestamp`, ±300초 리플레이 방지) 헤더 검증 필수.
- 엔드포인트 action:
  - `health`: GAS 버전, 트리거 상태, 최근 실행 시각 반환
  - `sync_config`: 스케줄 시간/타임존/루트 폴더 ID/IG User ID/토큰(옵션) 동기화 → `PropertiesService.getScriptProperties()` 저장
  - `publish_ready_folder`: 로컬 앱이 사전 준비한 특정 `folder_id`의 게시를 GAS가 대행 실행
  - `status`: 최근 슬롯 실행 로그 반환

#### Script Properties 저장 키
- `QUEUE_FOLDER_ID`, `TEMPLATES_FOLDER_ID`, `IG_USER_ID`, `META_ACCESS_TOKEN`, `META_API_VERSION`, `WEBHOOK_HMAC_SECRET`, `SCHEDULE_TIMES_JSON` (예: `["12:00","18:00","21:00"]`), `LAST_SLOT_KEY`, `GEMINI_API_KEY`(선택: PC 오프라인 캡션 생성용).

---

### 4.6 Google Chrome CDP 제어 모듈

#### OS별 기본 Chrome 실행 파일 및 기본 User Data 경로
| OS | Chrome 실행 경로 (우선 탐색) | 기본 User Data Directory (참고) |
|---|---|---|
| **macOS (Apple Silicon)** | `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` | `~/Library/Application Support/Google/Chrome` |
| **Windows (x64)** | `C:\Program Files\Google\Chrome\Application\chrome.exe` (또는 `%LOCALAPPDATA%\Google\Chrome\...`) | `%LOCALAPPDATA%\Google\Chrome\User Data` |
| **Debian Linux** | `/usr/bin/google-chrome` (또는 `google-chrome-stable`, `/usr/bin/chromium`) | `~/.config/google-chrome` |

#### 핵심 함정 및 연결 전략 (Chrome 프로필 잠금 & Chrome 136+ 제한)
1. **프로필 잠금**: 이미 실행 중인 Chrome이 기본 User Data Directory에 `SingletonLock`을 걸고 있으면, 동일 프로필로 새 디버깅 인스턴스를 띄울 수 없습니다.
2. **Chrome 136+ 보안 정책**: 최신 Chrome에서는 기본 User Data Directory에 `--remote-debugging-port` 플래그가 무시될 수 있어, 반드시 **별도의 `--user-data-dir`**를 지정해야 CDP 연결이 안정적으로 동작합니다.

이를 위해 **2가지 연결 모드**를 지원합니다:
- **Mode A (기본 권장) — 앱 전용 Persistent Chrome 프로필**:
  - 경로: `~/.olligi/chrome-profile` (Windows: `%APPDATA%\Olligi\chrome-profile`)
  - 앱이 시스템 Chrome을 `--user-data-dir=... --remote-debugging-port=9222 --no-first-run` 옵션으로 실행 후 `playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")`로 연결.
  - 최초 1회 사용자가 이 창에서 Google / Meta / Gemini / Claude에 로그인하면 세션 쿠키가 유지되며, 사용자의 평소 Chrome 창과 충돌하지 않음.
- **Mode B (고급 선택) — 기존 실행 디버깅 포트 Chrome 연결**:
  - 사용자가 직접 디버깅 포트로 띄운 Chrome(앱이 OS별 런처 스크립트/바로가기 생성 지원)의 `http://127.0.0.1:{port}`에 attach.

#### 초기 설정 마법사 자동화 vs 사용자 수동 클릭 경계
| 단계 | 자동화 (Chrome CDP) | 사용자 직접 수행 (안전 경계) |
|---|---|---|
| Google / Meta / AI 로그인 | 로그인 페이지 오픈 및 세션 완료 감지 | ID/비밀번호 입력, 2FA, CAPTCHA |
| Meta 앱 및 Instagram 연결 | `developers.facebook.com` 앱 페이지/Graph Explorer 오픈, 가이드 배너 표시 | 약관 동의, 앱 권한 최종 승인 클릭 |
| Long-Lived Token 변환 | Graph API 교환 호출, IG User ID(`@eueuruaa`) 자동 검증, Keyring 저장 | (필요 시) 권한 팝업 승인 |
| GAS 배포 | `script.google.com` 프로젝트 페이지 오픈, 클립보드 복사 지원/코드 삽입 보조 | Google OAuth 권한 승인 팝업("안전하지 않은 앱 계속" 등) |

---

## 5. 데이터베이스 및 설정 스키마

### 5.1 SQLite DDL (`olligi/storage/database.py`)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jobs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    drive_folder_id     TEXT NOT NULL UNIQUE,
    original_name       TEXT NOT NULL,
    current_name        TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN (
                            'PENDING','PREPARING','READY','PUBLISHING','COMPLETED','FAILED','PAUSED'
                        )),
    media_type          TEXT NOT NULL DEFAULT 'IMAGE' CHECK (media_type IN ('IMAGE','CAROUSEL','REELS')),
    caption_source      TEXT CHECK (caption_source IN ('TXT_FILE','GEMINI_API','CLAUDE_API','GEMINI_WEB','CLAUDE_WEB')),
    caption_text        TEXT,
    template_source     TEXT CHECK (template_source IN ('FOLDER','SHARED_RULE','SHARED_DEFAULT','SHARED_FALLBACK','AI_GENERATED','BUILTIN')),
    compose_mode        TEXT NOT NULL DEFAULT 'MODE_1',
    queue_order         INTEGER NOT NULL DEFAULT 0,
    ig_media_id         TEXT,
    ig_permalink        TEXT,
    retry_count         INTEGER NOT NULL DEFAULT 0,
    last_error_code     TEXT,
    last_error_message  TEXT,
    scheduled_slot      TEXT,         -- 예: "2026-12-19T12:00+09:00"
    drive_created_at    TEXT,
    published_at        TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS job_assets (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    sort_index          INTEGER NOT NULL,
    drive_file_id       TEXT NOT NULL,
    file_name           TEXT NOT NULL,
    mime_type           TEXT NOT NULL,
    local_raw_path      TEXT,
    local_rendered_path TEXT,
    rendered_drive_id   TEXT,
    temp_public_url     TEXT,
    public_url_active   INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS publish_logs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id              INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    level               TEXT NOT NULL CHECK (level IN ('DEBUG','INFO','WARN','ERROR')),
    stage               TEXT NOT NULL,  -- SCAN, LOCK, CAPTION, TEMPLATE, COMPOSE, HOST, PUBLISH, RENAME, CLEANUP
    executor            TEXT NOT NULL,  -- DESKTOP | GAS
    message             TEXT NOT NULL,
    meta_json           TEXT,           -- 민감정보 마스킹 후 저장
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS templates_cache (
    drive_file_id       TEXT PRIMARY KEY,
    file_name           TEXT NOT NULL,
    aspect_hint         TEXT,
    local_path          TEXT NOT NULL,
    modified_time       TEXT NOT NULL,
    synced_at           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS token_state (
    provider            TEXT PRIMARY KEY,   -- 'meta_ig' | 'google_drive'
    account_label       TEXT,               -- '@eueuruaa'
    issued_at           TEXT,
    expires_at          TEXT,
    last_verified_at    TEXT,
    status              TEXT NOT NULL       -- 'VALID' | 'EXPIRING_SOON' | 'EXPIRED'
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_order ON jobs(status, queue_order, drive_created_at);
CREATE INDEX IF NOT EXISTS idx_logs_job_time ON publish_logs(job_id, created_at);
```

### 5.2 설정 파일 예시 (`~/.olligi/config.json`)
> 비밀 값(API 키, Access Token, HMAC 시크릿)은 이 파일에 절대 저장하지 않고 OS Keyring에만 저장합니다.

```json
{
  "version": "1.0",
  "instagram": {
    "target_username": "eueuruaa",
    "graph_api_version": "v21.0",
    "enabled_media_types": ["IMAGE", "CAROUSEL"],
    "reels_enabled": false,
    "over_ten_images_policy": "TRUNCATE_TO_10"
  },
  "drive": {
    "queue_folder_name": "올리기도우미_대기열",
    "queue_folder_id": "",
    "templates_folder_name": "올리기도우미_템플릿",
    "templates_folder_id": "",
    "completed_suffix": "_완료",
    "ignore_suffix": "_보류",
    "mark_failed_suffix": false,
    "save_rendered_backup": true,
    "save_ai_caption_file": true
  },
  "schedule": {
    "enabled": true,
    "timezone": "Asia/Seoul",
    "times": ["12:00", "18:00", "21:00"],
    "active_days": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
    "batch_limit_mode": "COUNT",
    "batch_limit_count": 1,
    "queue_sort": "FIFO",
    "prepare_minutes_before": 15
  },
  "ai": {
    "text_provider_order": ["gemini_api", "claude_api", "gemini_web", "claude_web"],
    "image_provider_order": ["gemini_api", "gemini_web"],
    "gemini_text_model": "gemini-2.5-flash",
    "gemini_image_model": "imagen-3.0-generate-002",
    "claude_text_model": "claude-sonnet-4-20250514",
    "txt_post_process": "AS_IS",
    "language": "ko",
    "brand_tone": "담백하고 친근한 어조, 이모지 1~3개, 과장 금지",
    "fixed_hashtags": [],
    "footer_text": ""
  },
  "template": {
    "compose_mode": "MODE_1",
    "aspect_ratio": "4:5",
    "enable_text_overlay": true,
    "font_family": "Pretendard",
    "watermark_position": "bottom_right",
    "watermark_opacity": 0.75
  },
  "media_hosting": {
    "strategy": "DRIVE_TEMP_PUBLIC",
    "external_bucket_provider": null
  },
  "chrome": {
    "mode": "DEDICATED_PROFILE",
    "executable_path": "",
    "profile_dir": "",
    "debug_port": 9222,
    "headless_for_web_ai": false
  },
  "gas": {
    "enabled": true,
    "web_app_url": "",
    "backup_trigger_interval_min": 15
  },
  "notifications": {
    "os_notify_on_success": true,
    "os_notify_on_failure": true,
    "token_expiry_warn_days": [7, 3, 1]
  }
}
```

---

## 6. 보안 및 자격증명 아키텍처

1. **OS Keyring 저장 항목** (`service_name = "com.doguri.olligi"`):
   - `meta_long_lived_token`, `meta_app_id`, `meta_app_secret`, `meta_ig_user_id`
   - `google_oauth_client_json`, `google_oauth_token_json`
   - `gemini_api_key`, `claude_api_key`
   - `gas_hmac_secret`
   - `external_storage_credentials` (선택)
2. **최소 권한 OAuth 스코프**:
   - Meta Graph API: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`
   - Google Drive API: `https://www.googleapis.com/auth/drive` (기존 사용자가 직접 만든 폴더의 조회/리네임/`appProperties` 변경 필요; `drive.file`은 앱이 생성한 파일만 접근 가능해 제약 존재 — 초기 설정 안내에 명시)
3. **토큰 만료 D-7 자동 알림 및 갱신 파이프라인**:
   - 앱 시작 시 및 매일 09:00 `GET /debug_token` (또는 `expires_at` 메타데이터)으로 잔여일 계산.
   - D-7, D-3, D-1에 OS 알림 + 대시보드 배너 표시 → "지금 갱신" 클릭 시 섹션 1.3 시퀀스 실행 후 Keyring과 GAS Script Properties 동시 업데이트.
4. **로그 마스킹 필터 (`secrets.py`)**:
   - 로거 `logging.Filter`에서 `EA[A-Za-z0-9]{20,}`, `AIza[A-Za-z0-9_-]{20,}`, `sk-ant-[A-Za-z0-9_-]+`, `access_token=[^&\s]+` 패턴을 `***REDACTED***`로 치환.
5. **임시 공개 파일 보안**:
   - 원본 파일이 아니라 합성된 `_rendered/` 게시용 파일에만 임시 공개 권한을 부여하고, 게시 완료/최종 실패 즉시 권한을 회수.

---

## 7. 크로스 플랫폼 빌드 및 패키징 명세

### 7.1 공통 PyInstaller 전략
- **`--onedir` 모드 권장**: macOS `.app`, Windows, Debian Linux 모두에서 시작 속도가 빠르고 Qt/Playwright/Pillow 동적 라이브러리 로딩 오류가 적음.
- **Playwright 브라우저 미번들링**: `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`로 빌드하고 사용자 시스템 Chrome을 CDP로 연결 → 설치 패키지 크기 약 400MB 절감 (최종 목표 120~180MB).
- 내장 한글 폰트(`olligi/imaging/fonts/`), `selectors.json`, 아이콘 리소스를 `--add-data`로 포함.

### 7.2 플랫폼별 산출물 및 설치 통합
| 플랫폼 | 아키텍처 | 산출물 | 패키징 도구 | 자동 실행 / 통합 |
|---|---|---|---|---|
| **macOS** | Apple Silicon (`arm64`) | `Olligi-macos-arm64.dmg` (`올리기도우미.app`) | PyInstaller + `create-dmg` | `~/Library/LaunchAgents/com.doguri.olligi.plist`, 메뉴바 트레이 |
| **Windows** | `x64` | `Olligi-Setup-win-x64.exe` (또는 `.msi`) | PyInstaller + Inno Setup 6 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, 시스템 트레이 |
| **Debian Linux** | `amd64`, `arm64` | `olligi_1.0.0_{arch}.deb` | PyInstaller + `dpkg-deb` | `/usr/share/applications/olligi.desktop`, `~/.config/systemd/user/olligi.service`, `Depends: libxcb-cursor0, libsecret-1-0, libnss3` |

- **Linux 의존성 주의**: PySide6(Qt6) 실행을 위해 Debian `.deb` `control` 파일의 `Depends`에 `libxcb-cursor0`, `libxkbcommon-x11-0`, `libgl1`, `libsecret-1-0`(keyring 백엔드)을 명시.
- **서명/공증(출시 단계)**: macOS `codesign` + `notarytool`, Windows EV/OV 코드 서명 적용 권장. 미서명 초기 빌드는 설치 안내 문서에 Gatekeeper/SmartScreen 허용 절차 기재.

### 7.3 CI/CD 매트릭스 (GitHub Actions 개요)
- Runners:
  - `macos-latest` (Apple Silicon 네이티브 `arm64` 빌드)
  - `windows-latest` (`x64` 빌드 + Inno Setup)
  - `ubuntu-24.04` (`amd64` `.deb` 빌드) 및 `ubuntu-24.04-arm` (`arm64` `.deb` 빌드)
- 태그(`v*`) 푸시 시 `pytest` 단위 테스트 통과 후 4개 타깃 아티팩트 빌드 및 GitHub Release 자동 첨부.

---

## 8. 테스트 및 검증 전략

### 8.1 자동화 테스트 (`pytest`)
- **단위 테스트 (`tests/unit/`)**:
  - `caption_rules`: `.txt` 우선순위(caption > script > 첫 파일), UTF-8/CP949 인코딩, 빈 파일 fallback, 2,200자/30해시태그 트리밍.
  - `template_resolver`: 폴더 내 → `rules.json` 키워드 → 비율 기본값 → AI 생성 폴백 우선순위.
  - `state_machine`: 중복 게시 차단(`ig_media_id` 존재 시 skip), TTL 만료 락 회수, 리네임 실패 복구.
  - `secrets`: 로그 마스킹 정규식 검증.
- **이미지 합성 회귀 테스트 (`tests/unit/test_imaging.py`)**:
  - EXIF 회전된 세로 사진, HEIC, PNG(알파), 가로 파노라마 각각에 대해 Mode 1/2/3 결과 해상도(`1080×1350`, `1080×1080`), sRGB 모드, 파일 크기 ≤ 8MB, 한글 텍스트 오버플로우 방지 확인.
- **통합 테스트 (`tests/integration/`)**:
  - `respx`/`httpx` Mock 기반 Meta Graph API 단일·캐러셀·릴스 시퀀스, 429/5xx 재시도, 190 토큰 만료 처리.
  - Mock Drive API 기반 `_완료` 리네임 및 임시 공개 권한 회수 검증.
  - GAS 코드: `clasp` + 로컬 단위 어서션(순수 JS 로직 모듈 분리 검증).

### 8.2 수동 E2E / OS 스모크 체크리스트
1. **드라이런 검증**: 실제 폴더(단일/캐러셀, `.txt` 있음/없음, 전용 템플릿/공용/AI)를 드라이런으로 실행해 캡션·합성 결과·URL 검증 통과 확인.
2. **테스트 게시 및 중복 방지**: `@eueuruaa`에 테스트 게시물 1건 업로드 후 `_완료` 접미사 부여 확인 → 앱 재시작 및 GAS 수동 트리거 호출 시 재업로드 0건 확인.
3. **PC OFF 클라우드 백업 검증**: `READY` 상태 폴더 1개를 남겨둔 채 로컬 앱 종료 → GAS 트리거 실행 후 게시 및 `_완료` 처리 확인.
4. **Chrome Fallback & 안전 중단**: API 키 비활성 상태에서 Gemini/Claude 웹 캡션 생성 성공 확인 + 로그아웃 상태에서 안전 일시정지 및 사용자 알림 동작 확인.
5. **3대 OS 설치 검증**: macOS `arm64`, Windows `x64`, Debian Linux 클린 환경에서 패키지 설치 → 첫 실행 → 시스템 트레이 → Chrome 연동 → 정상 종료 검증.
