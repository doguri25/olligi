# 올리기도우미 (Olligi) Google Apps Script 배포 가이드

이 디렉터리의 `.gs` 파일과 `appsscript.json`은 PC가 꺼져 있거나 로컬 앱이 실행되지 않은 상태에서도 예약 시간(`12:00 / 18:00 / 21:00` KST)의 누락 게시물을 백업 게시하고 중복을 방지하는 클라우드 컴패니언입니다.

## 설치 순서

1. 올리기도우미 앱의 **초기 설정 마법사** 또는 **설정 → GAS**에서 "Apps Script 열기"를 클릭해 [script.google.com](https://script.google.com/home)으로 이동합니다.
2. 새 프로젝트를 생성하고 아래 파일을 추가합니다.
   - `appsscript.json` (프로젝트 설정에서 매니페스트 표시 활성화 후 덮어쓰기)
   - `LockManager.gs`, `DriveManager.gs`, `InstagramPublisher.gs`, `CaptionFallback.gs`, `Code.gs`
3. 왼쪽 **서비스 (+)** 에서 **Drive API (v3)** 를 추가합니다 (식별자: `Drive`).
4. **프로젝트 설정 → 스크립트 속성**에 아래 값을 등록합니다 (또는 앱의 설정 동기화 사용):
   - `QUEUE_FOLDER_ID`: `올리기도우미_대기열` 폴더 ID
   - `IG_USER_ID`: Instagram Business Account ID (`@eueuruaa`)
   - `META_ACCESS_TOKEN`: Long-Lived Access Token (60일)
   - `WEBHOOK_HMAC_SECRET`: 올리기도우미 설정과 동일한 임의 시크릿 문자열
   - `SCHEDULE_TIMES_JSON`: `["12:00","18:00","21:00"]`
   - (선택) `GEMINI_API_KEY`: PC 오프라인 시 `.txt` 없는 폴더의 캡션 생성용
5. **배포 → 새 배포 → 웹 앱** 선택 후 URL을 올리기도우미 설정에 붙여넣습니다.
6. 편집기에서 `setupTriggers` 함수를 1회 실행해 15분 간격 백업 트리거를 활성화합니다.
