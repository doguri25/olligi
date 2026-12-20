# 올리기도우미(Olligi) 개인정보처리방침

최종 수정일: 2026-12-19

올리기도우미는 사용자의 PC에서만 실행되는 데스크톱 앱입니다. 개발자는 별도 서버를 운영하지 않으며, 사용자의 데이터를 수집하거나 전송받지 않습니다.

## 처리하는 정보와 보관 위치

- **Google Drive**: 사용자가 `Google Drive 연결`로 허용한 경우에만 사용합니다.
  - 사용자가 지정한 게시 대기 · 템플릿 폴더의 사진 · 캡션 파일을 읽습니다.
  - 앱 작업 폴더(게시 대기열 · 템플릿 · `_rendered` · 백업 폴더)를 만들고, 합성한 결과 이미지 · 캡션 텍스트 · 앱에서 직접 작성한 게시물의 `_완료` 백업(설정에서 끌 수 있음)을 올려 둡니다.
  - 게시 결과에 따라 폴더 이름을 바꾸고(완료 · 실패 표시), 파일 속성(appProperties)에 처리 상태를 기록합니다.
  - 인스타그램 업로드용으로 임시 공개 링크를 만들었다가 게시 후 해제하고, 임시 파일은 삭제합니다.
- **Instagram / Meta**: 사용자가 입력한 토큰으로 Meta Graph API를 호출해 사용자의 인스타그램 계정에 게시합니다.
- **AI 캡션(선택)**: 사용자가 Claude(Anthropic) 또는 Gemini(Google)를 설정한 경우, 캡션 생성을 위해 사진(Google Drive에서 가져온 사진 포함)과 안내 문구를 해당 서비스로 보냅니다.
- **토큰 · 키**: Google OAuth 토큰, Meta 토큰, API 키는 운영체제의 보안 저장소(macOS 키체인, Windows 자격 증명 관리자, Linux Secret Service)에 저장합니다.
- **PC에 저장되는 앱 데이터**: 사용자 홈 폴더의 `.olligi` 폴더에 설정(config.json), 게시 기록 · 캡션 · 로그(olligi.db, logs), 작업용 사진 · 합성 이미지(work, direct_posts), 앱 전용 브라우저 프로필(chrome-profile, playwright-chromium — Meta · Gemini · Claude 웹 로그인 상태 포함)을 저장합니다.
- **업데이트 확인**: 새 버전 확인을 위해 GitHub 릴리스 정보를 조회합니다.

위 정보는 사용자의 PC와 사용자가 직접 연결한 서비스(Google, Meta, 선택한 AI · 저장소 서비스) 사이에서만 오가며, 개발자에게 전송되지 않습니다. 광고 · 분석 · 추적 도구를 사용하지 않습니다.

## Google 사용자 데이터

Google API에서 받은 정보의 사용 · 다른 앱으로의 전송은 [Google API 서비스 사용자 데이터 정책](https://developers.google.com/terms/api-services-user-data-policy)(제한적 사용 요건 포함)을 따릅니다. Google Drive 데이터는 위에 적은 게시 기능과, 사용자가 켠 경우 AI 캡션 생성에만 씁니다. 개발자가 열람하거나 광고에 쓰거나 제3자에게 판매하지 않으며, AI 모델 학습에 쓰지 않습니다.

## 삭제 · 연결 해제

- 앱 설정 → `Google Drive` 탭의 **연결 해제**를 누르면 저장된 Google 토큰을 지웁니다.
- Google 계정의 [타사 앱 액세스 관리](https://myaccount.google.com/connections)에서 언제든 권한을 취소할 수 있습니다.
- 앱을 삭제한 뒤 홈 폴더의 `.olligi` 폴더와 보안 저장소의 `com.doguri.olligi` 항목을 지우면 PC에 남은 정보가 모두 삭제됩니다. Google Drive에 올린 파일은 Drive에서 직접 지워 주세요.

## 문의

[GitHub Issues](https://github.com/doguri25/olligi/issues)로 문의해 주세요.
