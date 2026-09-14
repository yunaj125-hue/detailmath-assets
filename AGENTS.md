# detailmath-assets — Codex 운영 규칙

- 당분간 Codex를 기본 작업 에이전트로 사용한다.
- 이미지·문서 원본과 생성 산출물을 구분하고, 토큰·개인정보·로컬 전용 파일은 커밋하지 않는다.
- 현재 작업 파일만 명시적으로 stage하며 `git add -A`를 사용하지 않는다.

## 기기 전환 고정 명령

- `스레드 마감`은 `백업해`, `스레드 시작`은 `이어서 작업`과 같은 뜻이다.
- `백업해`: 변경 검토와 필요한 검증 후 현재 작업만 커밋·push한다. annotated tag
  `codex-device-handoff`를 현재 커밋으로 이동하고 태그 메시지에
  `branch=<원격 브랜치명>`을 기록한 뒤 원격 브랜치·태그의 커밋 일치를 확인한다.
  이 전용 태그만 강제 갱신할 수 있으며 브랜치 강제 push는 금지한다.
- `이어서 작업`: 로컬 변경을 먼저 확인하고 origin의 브랜치와 태그를 fetch한다.
  `codex-device-handoff`의 `branch=` 브랜치로 안전하게 전환한 뒤
  `git pull --ff-only`하고 최근 커밋을 읽어 작업을 계속한다.
- main 직접 push가 안전하지 않거나 정책상 불가하면 `codex/handoff-YYYYMMDD-HHMM`
  브랜치를 만들어 백업한다.
- 로컬 변경 충돌, 태그 누락, 원격 브랜치 삭제가 있을 때만 대표에게 묻는다.
- 두 고정 명령은 merge, 배포, 공개 업로드, 외부 발송을 승인하지 않는다.
- `~/Projects/detailmath-os/scripts/codex_device_sync.sh`가 있으면 Git 마감 뒤 `close`,
  시작 최신화 뒤 `start`를 실행해 공통 인계와 허용된 Git 제외 산출물을 확인한다.
