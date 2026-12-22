# 올리기도우미 (Olligi)

Google Drive 폴더에 사진과 텍스트를 올려두면 매일 **12:00 / 18:00 / 21:00 (KST 기본)** 에 자동으로 캡션 작성, 사진 템플릿 합성, 인스타그램(`@eueuruaa`) 업로드, 완료 폴더 이름 변경(`_완료`)까지 수행하는 크로스 플랫폼 데스크톱 앱입니다.

- **저장소**: https://github.com/doguri25/olligi
- **문서**: [PRD.md](PRD.md) · [TECH_SPEC.md](TECH_SPEC.md) · [GAS 배포 가이드](gas/README.md)

## 주요 기능

1. **Google Drive 자동 감시 & `_완료` 처리**
   - 기본 폴더: `올리기도우미_대기열` (감시), `올리기도우미_템플릿` (공용 템플릿) — 설정에서 변경 가능
   - `appProperties` 분산 락 + `ig_media_id` 멱등성 가드로 로컬 앱과 GAS 간 중복 게시 방지
   - 업로드 완료 폴더 이름 뒤에 `_완료` 자동 부여 (`_보류` 폴더는 기본 무시)
2. **예약 스케줄링 & 큐 제어**
   - 기본: 매일 `12:00`, `18:00`, `21:00` (`Asia/Seoul`), 1회당 1개(FIFO) 순차 업로드
   - 설정에서 시간·요일·타임존·1회 업로드 개수(N개/전체)·정렬 기준 변경 가능
3. **캡션 참조 & AI 자동 작성 (API 우선 → Chrome 웹 Fallback)**
   - 폴더 내 `caption.txt` > `script.txt` > 첫 `.txt` 우선 참조 (UTF-8 / CP949 자동 감지)
   - 없으면 Gemini / Claude API로 멀티모달 생성, 키가 없거나 실패 시 로그인된 Chrome으로 `gemini.google.com` / `claude.ai` 직접 제어
   - CAPTCHA / 2FA / 로그인 만료 감지 시 우회하지 않고 안전하게 일시 정지 후 사용자 확인 알림
4. **3단계 템플릿 자동 판단 & 3가지 합성 모드**
   - 탐색 순서: ① 폴더 내 `template.*` / `template/` → ② `올리기도우미_템플릿` 공용 폴더 → ③ AI 생성(불가 시 내장 미니멀 프레임)
   - **Mode 1 (기본)**: PNG 프레임/오버레이 + 텍스트 합성
   - **Mode 2 (설정 전환)**: 카드뉴스형 레이아웃
   - **Mode 3 (설정 전환)**: 비율 보정(블러/단색 패딩) + 워터마크/프레임 단순 합성
5. **게시물 유형 지원**
   - 기본: 단일 이미지(`IMAGE`) + 캐러셀(`CAROUSEL`, 최대 10장)
   - 설정 토글: 릴스(`REELS`, MP4/MOV) 지원
6. **하이브리드 실행 (Meta Instagram Graph API + Google Apps Script + Chrome CDP)**
   - Meta 개발자 앱/토큰 초기 설정, 60일 토큰 갱신, GAS 배포 보조는 로그인된 Chrome으로 지원
   - 실제 업로드는 Meta Graph API + GAS 15분 폴링 백업 트리거로 안정 실행 (PC 전원 OFF 시 `READY` 폴더 자동 게시)
   - 선택형 임시 호스팅: Drive 임시 공개(기본) 또는 Cloudflare R2 / AWS S3 / GCS HMAC 버킷
7. **크로스 플랫폼 설치 패키지**
   - macOS Apple Silicon (`arm64`): `Olligi-macos-arm64.dmg`
   - Windows (`x64`): `Olligi-Setup-win-x64.exe`
   - Debian Linux (`amd64`): `olligi_1.6.0_amd64.deb`

## v1.6.0 주요 업데이트

- **더 간단한 인스타그램 연결**: 간편 계정 연결의 **토큰 복사 · 붙여넣기** 탭에서 **Instagram 토큰 발급 열기**를 누르면 사용 중인 Chrome에 Meta 앱 콘솔이 열립니다. `Instagram → API setup with Instagram business login → Generate token`으로 만든 토큰을 복사하고 앱으로 돌아오면 자동으로 계정을 찾습니다. Facebook 페이지, App Secret, Redirect URI가 필요 없습니다. (인스타그램 프로페셔널 계정과 Meta 앱은 필요)
  - 버튼을 누른 뒤 클립보드가 바뀔 때만 토큰인지 확인하고, 토큰을 찾거나 취소하거나 창을 닫으면 확인을 멈춥니다.
  - 이렇게 받은 토큰(`IG…`)은 PC 앱에서만 쓸 수 있습니다. GAS 백업 게시까지 쓰려면 Facebook 로그인 토큰(`EA…`)으로 연결하세요.
- **토큰 자동 연장**: 모든 계정의 토큰을 매일, 그리고 앱을 켤 때 확인해 만료 45일 전부터 자동으로 연장합니다. `EA…` 토큰은 App ID · App Secret이 저장되어 있어야 합니다. 페이지 토큰으로 게시할 수 있는 계정은 만료되지 않는 페이지 토큰을 씁니다. 남은 기간은 대시보드에 표시됩니다.
- **1-클릭 메타 로그인**은 이미 로그인된 내 Chrome에서 열립니다. **초기 설정 마법사**에서 Google Drive도 바로 연결할 수 있습니다.
- **중복 게시 방지**: 게시 직후 Drive나 로컬 기록에 실패해도 같은 게시물을 다시 올리지 않습니다. 응답이 끊기거나 게시 도중 앱이 꺼져 결과를 모르면 폴더를 **일시정지**하고, 다시 올리기 전에 인스타그램 확인을 요청합니다. 이미 올라간 폴더는 Drive에서 이름 끝에 `_완료`를 붙이면 대기열에서 빠집니다. '지금 바로 게시'와 예약은 동시에 실행되지 않습니다.
- **사진 4장 이상 폴더 게시 실패 수정**: 합성 결과 백업이 켜져 있으면 Drive 속성 길이 제한(124바이트)에 걸리던 기록을 없앴습니다. 긴 한글 오류 때문에 재시도 횟수가 저장되지 않던 문제도 고쳤습니다.
- **멈춘 게시물 복구**: 일시정지되거나 3회 실패한 폴더도 대기열에서 직접 다시 올릴 수 있습니다. 앱이 꺼져 있어 놓친 직접 예약은 실패로 표시되어 다시 게시할 수 있습니다.
- **계정별 설정 분리**: 워터마크 · 전용 폴더 · 토큰이 다른 계정과 섞이지 않습니다. 설정 화면의 Meta 입력칸과 워터마크는 활성 계정에 저장됩니다. 예전 설정은 처음 실행할 때 계정별 값으로 옮겨집니다.
- **화면 정리**: 1100×700 창에서도 잘리지 않게 버튼 · 입력칸 높이를 줄였습니다. 다크 모드에서 보이지 않던 아이콘 · 마법사 제목 · 링크를 고쳤습니다. 설정 탭 이름은 `브라우저 · Meta · 테마`, `정보`로 짧아졌습니다.
- **GAS 백업을 쓰는 경우 `gas/DriveManager.gs`와 `gas/Code.gs`를 다시 배포하세요.** 그래야 게시 결과를 모르는 폴더와 `_완료_2`처럼 번호가 붙은 완료 폴더를 GAS가 다시 올리지 않습니다.

## v1.5.2 주요 업데이트

- **내 Google Chrome 그대로 조작**: 계정 연결의 **Chrome 자동 가져오기**가 앱 전용(새) Chrome 프로필 대신 지금 쓰고 있는 Chrome(기존 로그인 · 탭 그대로)을 직접 조작합니다. Meta 앱 콘솔 · Graph API Explorer · script.google.com 열기 버튼도 사용 중인 Chrome에 새 탭으로 엽니다.
  - Chrome 136부터 기본 프로필에는 디버깅 실행 옵션이 막혀 있어, Chrome 144 이상의 원격 디버깅 스위치를 씁니다. 꺼져 있으면 Chrome 주소창에 `chrome://inspect/#remote-debugging`을 입력해 켜 주세요(macOS는 앱이 이 화면을 대신 엽니다). 다 쓴 뒤 같은 화면에서 끌 수 있습니다.
  - 앱이 연결할 때마다 Chrome이 원격 디버깅 **허용**을 묻습니다. 앱은 자기가 연 탭만 닫고, 다운로드 위치 같은 Chrome 설정은 바꾸지 않습니다. 진행 중 **진행 취소**를 누르면 허용 대기 중에도 멈춥니다.
  - 설정 → 브라우저 엔진에 **내 Google Chrome 그대로** 항목이 추가되었습니다(연결마다 허용이 필요해 예약 작업용으로는 내장 브라우저를 권장). 내 Chrome이 원격 디버깅 포트 9222를 쓰는 중이면 앱 브라우저는 옆 포트로 자동으로 비켜 뜹니다.

## v1.5.1 주요 업데이트

- **Google Drive OAuth 원클릭 연결**: 설정 → `Google Drive` 탭의 **Google Drive 연결** 버튼이 다운로드 폴더에서 가장 최근의 `client_secret*.json`(Google Cloud의 **데스크톱 앱** OAuth 클라이언트)을 자동으로 찾아 브라우저에서 Google 로그인 · 허용을 받고, 토큰을 앱이 직접 OS Keyring에 저장합니다. 다른 파일을 쓰려면 **JSON 파일 선택…**, 끊으려면 **연결 해제**를 누르세요.
  - 로그인 대기는 최대 5분이며, 다시 연결해도 항상 갱신 토큰(refresh token)을 받습니다. 다운로드 폴더에 JSON이 없으면 이전에 연결했던 클라이언트로 다시 연결합니다.
  - 앱이 Google Drive 데이터를 어떻게 쓰는지는 [개인정보처리방침](PRIVACY.md)에 정리했습니다.
  - Google Cloud의 OAuth 앱을 **테스트** 상태로 두면 Google 정책상 7일마다 다시 연결해야 합니다. **프로덕션**으로 게시하면 유지되며, 첫 로그인 때 '확인되지 않은 앱' 화면에서 `고급 → 이동`을 한 번 눌러야 합니다.
- **직접 작성 · 예약 화면 레이아웃**: 창 크기와 상관없이 가로 스크롤이 생기지 않도록 버튼 · 옵션 줄이 좁으면 다음 줄로 넘어가고, 오른쪽 미리보기 · 예약 목록은 창이 낮으면 세로로 스크롤되어 목록과 버튼이 겹치지 않습니다. 예약 목록은 올해 날짜의 연도를 생략하고 유형 · 상태를 한글(사진 · 예약 등)로 짧게 표시합니다.
- **첨부 삭제 시 미리보기 동기화**: 첨부 사진을 삭제하거나 순서를 바꾸면 오른쪽 피드 미리보기가 바로 바뀌고, 모두 지우면 미리보기도 비워집니다.
- **설정 화면 잘림 수정**: 모든 설정 탭이 세로 스크롤되어 `브라우저 · Meta · GAS · 테마` 등의 입력칸이 잘리지 않습니다. `계정 관리` 탭은 **계정 목록**과 **선택 계정 개별 설정(별칭 · 폴더 · 워터마크 · 톤)** 두 구역으로 나뉘며 목록이 항상 보입니다.

## v1.5.0 주요 업데이트

- **Chrome 직접 조작으로 토큰 · Meta API 자동 입력**: 간편 계정 연결의 첫 탭 **Chrome 자동 가져오기**(설정 → `브라우저 · Meta · GAS · 테마` → `Chrome 자동 가져오기` 버튼으로도 열림)가 Google Chrome을 직접 조작해 Meta 앱 목록에서 **App ID**, 앱 설정에서 **App Secret**, Graph API Explorer에서 **권한 추가 · 액세스 토큰 생성**까지 진행하고 값을 자동으로 채운 뒤 연결된 인스타 계정을 조회합니다.
  - 앱 전용 Chrome 프로필을 사용하므로 Facebook 로그인은 최초 1회만 필요합니다.
  - 로그인 · 2단계 인증 · 비밀번호 재확인 · 권한 승인 팝업은 우회하지 않고 사용자가 Chrome 창에서 직접 처리하는 동안 기다립니다.
- **토큰 · API 간편 입력**: `.env` / `.json` / `.txt` **파일 불러오기**(UTF-8 / CP949), **붙여넣기** 시 토큰 자동 조회, **클립보드로 한 번에 채우기**(토큰 · App ID · App Secret · IG User ID 칸 일괄 입력)를 추가했습니다.
- **종료 시 자동 설치 업데이트**: 새 버전을 백그라운드로 받아 두었다가 앱을 종료(트레이 종료 · `Cmd+Q`)하면 자동으로 설치합니다. 업데이트 창의 **지금 재시작하여 설치**를 누르면 설치 후 새 버전을 바로 다시 엽니다.
  - 같은 버전의 자동 설치는 한 번만 시도합니다. 실패(UAC 거부 · 인증 취소 등)하면 다음 실행 때 알림을 띄우고, 업데이트 창에서 다시 설치할 수 있습니다.
  - macOS: DMG의 앱을 기존 앱 옆에 복사한 뒤 교체하며, 교체에 실패하면 기존 앱을 되돌립니다.
  - Windows: Inno Setup 무인 설치(`/VERYSILENT`) 후 재실행합니다. 설치 경로 때문에 관리자 권한(UAC) 확인이 1회 뜰 수 있습니다.
  - Debian: `pkexec apt-get install`로 설치 후 재실행합니다.
  - 설정 `정보 · 업데이트` 탭에서 끌 수 있으며, 소스 실행이거나 설치 폴더에 쓰기 권한이 없으면 종료 시 설치 파일을 여는 방식으로 대신합니다.

## v1.4.2 주요 업데이트

- **정상 토큰 오탐 `코드 190` 오류 수정**: Facebook 토큰(`EA...`)을 교차 호스트(`graph.instagram.com`)나 `debug_token`으로 시험할 때 반환되던 `Invalid OAuth access token - Cannot parse access token` 예외가 전체 탐색을 중단하던 문제를 해결했습니다.
- **최소 필드 · 페이지 전용 토큰 폴백 강화**: `me/accounts` 필드 오류 시 최소 필드(`id,name,access_token,instagram_business_account`)로 재시도하고, 각 페이지의 전용 토큰으로 `/{page_id}` 및 `/{page_id}/instagram_accounts`를 추가 조회합니다.
- **토큰 정규화 강화**: 줄바꿈으로 잘려 복사된 토큰, `Bearer ...`, 따옴표, URL 프래그먼트(`#access_token=...&expires_in=...`) 및 `+`/`/`/`=`/`|` 문자를 안전하게 추출·정제합니다.

## v1.4.1 주요 업데이트

- **Meta · Instagram 다중 전략 계정 자동 탐색**: 정상 작동하는 토큰에서도 `연결된 Instagram Professional 계정을 찾지 못했습니다` 오류가 나던 문제를 해결했습니다.
  - **Instagram Login API 토큰 (`IGAA...` / `IGA...` / `IGQ...`)** 지원 및 `graph.instagram.com` 자동 라우팅
  - **Facebook Page 토큰 (`/me`)**, **`connected_instagram_account`**, **`me/accounts` 페이지네이션(`limit=100`)** 지원
  - **비즈니스 포트폴리오 / 시스템 사용자 토큰 (`me/assigned_pages`, `me/businesses`)** 및 **`debug_token` `granular_scopes`** 자동 탐색
  - **직접 `Instagram User ID` 입력 폴백**(`IG_USER_ID=...` 또는 간편 계정 연결 다이얼로그 선택 입력칸) 및 토큰 소유자·승인 권한 진단 메시지 추가
- **실제 사용 중인 Google Chrome 브라우저 자동 감지**: 간편 계정 연결의 **브라우저 자동 감지** 탭이 기본적으로 기존 로그인 세션을 유지한 **사용 중인 Google Chrome**에서 Graph API Explorer를 열고, CDP/AppleScript DOM 스캔 및 복사(`Cmd+C` / `Ctrl+C`) 즉시 감지를 지원합니다.

## v1.4.0 주요 업데이트

- **첫 실행 속도 최적화 (약 4.8배 단축)**: 지연 뷰 생성(Lazy Loading), Keyring 인메모리 캐시, SVG 아이콘 픽스맵 캐시, 고속 내장 브라우저 탐지로 초기 창 표시 시간을 단축했습니다(`~4.7s → ~1.0s`).
- **버전 · 제작자 표기 & 자동 업데이트**: 사이드바 푸터와 설정 `정보 · 업데이트` 탭에 `올리기도우미 v1.4.0` 및 `만든사람: raccoon@ai.cne.go.kr`을 표시하고, GitHub Releases 기반 자동 업데이트 확인·다운로드·설치 실행을 추가했습니다.
- **macOS 스타일 계정 선택창 · 드롭다운 · 팝업 · 팝업메뉴**: 깨져 보이던 기본 콤보박스를 원형 그라데이션 아바타와 셰브론이 포함된 macOS 스타일 `MacAccountPicker`로 교체하고, 앱 전역의 `QComboBox`, `QMenu`, `QDialog`, `QMessageBox`, `QWizard`, `QCalendarWidget`, `QToolTip`, `QCheckBox`, `QProgressBar`를 둥근 반투명 macOS 스타일(`Fusion` + 전역 폴리셔)로 통일했습니다. 내장 Playwright Chromium도 앱에서 원클릭으로 설치·감지할 수 있습니다.
- **토큰 · API 발급 바로가기 버튼**: 설정 화면, 간편 계정 연결 마법사, 초기 설정 마법사의 모든 토큰/API 키 입력칸 옆에 공식 발급·검사 페이지(Meta Graph Explorer, Token Debugger, Meta 앱 콘솔, AI Studio Gemini, Anthropic Claude, GAS, Google Drive/Cloud OAuth, Cloudflare R2) 바로가기 버튼을 추가했습니다.

## v1.3.0 주요 업데이트

- **자체 제작 커스텀 벡터(SVG) 아이콘 32종**: 앱 내 기본 이모지를 전부 제거하고 24×24 통일 그리드·HiDPI 2배 렌더링의 커스텀 벡터 아이콘(`olligi/ui/icons.py`)과 브랜드 로고로 전면 교체(라이트/다크 테마 자동 색상 연동).
- **글자 · 버튼 크기 전면 확대**: 본문 `15px`, 페이지 제목 `26px`, 히어로 제목 `28px`, KPI 숫자 `32px`, 주요 버튼 최소 높이 `44px`, 네비게이션 버튼 `46px`, 입력창 `40px`, 사이드바 `264px`, 테이블 행 높이 `40~42px`.

## v1.2.0 주요 업데이트

- **다중 인스타그램 · 메타 계정 프로필**: 계정별 Keyring 분리 저장(`acc:{id}:*`), 계정별 Drive 대기열 폴더/워터마크/브랜드 톤 개별 설정, 사이드바 원클릭 계정 전환 드롭다운, **직접 작성 · 예약** 시 올릴 계정 선택.
- **3-Way 간편 계정 연결 마법사 (`AccountConnectDialog`)**:
  1. **스마트 붙여넣기**: 토큰 1개(`EA...`) / JSON / `.env` 텍스트만 붙여넣으면 자동 파싱 → 60일 장기 토큰 변환 → 연결된 모든 인스타 계정 자동 조회 및 체크 선택.
  2. **1-클릭 메타 로그인**: 로컬 콜백 서버(`http://localhost:8765/callback`) + 브라우저 로그인만으로 자동 토큰 교환 및 계정 목록 선택.
  3. **브라우저 자동 감지**: Graph API Explorer에서 토큰을 생성하면 앱이 자동 감지해 계정 조회.

## v1.1.0 주요 업데이트

- **Playwright 내장 브라우저(Chromium) 지원**: 설정 및 초기 마법사에서 **내장 브라우저(Playwright Chromium)** 와 **외장 Google Chrome(전용 프로필 / 디버깅 포트)** 중 자유롭게 선택하고 원클릭으로 내장 Chromium을 설치·로그인할 수 있습니다.
- **시각적 업로드 시간 설정 UI**: 시·분 선택기(`HH:mm`), 시간 추가/삭제 리스트, 빠른 프리셋(`12/18/21시`, `09/18시`, `12/20시`), 요일(`월~일`) 토글 버튼 지원.
- **직접 작성 · 예약 게시 스튜디오**: Google Drive를 거치지 않고 앱에서 사진/영상을 드래그앤드롭해 인스타 피드 미리보기를 보며 캡션 작성·AI 생성·날짜/시간 예약 게시 및 즉시 게시는 물론, 완료 시 Drive 대기열 `_완료` 백업까지 지원합니다.
- **스튜디오 UI/UX 리디자인 & 다크/라이트 테마**: 그라데이션 히어로 카드, 상태 필 배지, 인스타 피드 미리보기 카드, 원클릭 라이트/다크 모드 전환.

## 개발 환경 실행

```bash
# 1. 의존성 설치 (Playwright 브라우저는 시스템 Chrome 사용으로 다운로드 생략)
PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv sync --dev

# 2. 자가 점검 (GUI 없이 핵심 모듈 검증)
uv run olligi --self-check

# 3. 테스트 실행
uv run pytest -v

# 4. 앱 실행
uv run olligi
```

## 빌드

```bash
# macOS Apple Silicon (.app / .dmg)
bash packaging/macos/build_dmg.sh

# Windows x64 (.exe) — PowerShell
./packaging/windows/build_win.ps1

# Debian Linux amd64 (.deb)
bash packaging/debian/build_deb.sh
```

태그(`v*`)를 푸시하면 GitHub Actions가 macOS Apple Silicon / Windows x64 / Debian amd64 빌드를 자동으로 수행하고 Release에 첨부합니다.

## 보안

- 모든 API 키, Meta Access Token, Google OAuth 토큰, GAS HMAC 시크릿은 `config.json`이 아닌 **OS Keyring**(macOS Keychain / Windows Credential Manager / libsecret)에 저장됩니다.
- 로그 출력 시 민감 토큰 패턴은 자동으로 `***REDACTED***`로 마스킹됩니다.
