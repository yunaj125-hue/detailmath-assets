# detailmath-assets

디테일매쓰 SNS 게시용 공개 에셋(카드 이미지). 전부 익명화 게이트 통과분 — 학생 데이터 없음.
원본 파이프라인: detailmath-blog(Private). 이미지는 Instagram 게시 순간에만 참조됨.

## 보안 게이트 (2026-07-19)

이 저장소는 **Public**이다 — 인스타 등 공개 게시용 이미지 전용.
- 학생 사진·리포트 캡처·내부 자료·토큰 절대 금지
- clone 후 `bash scripts/install_hook.sh` 1회 실행
- pre-commit은 staged **경로·파일명·텍스트·이미지 픽셀·메타데이터**를 실제 학생명 registry, 전화번호, 이메일, 내부 식별자, 토큰 패턴과 대조한다. 가림 이니셜·5명 미만 집단·교육기관/학년/점수 결합·개별 학생 서술도 결정론적으로 차단하며, 민감 경로는 로그에 원문 대신 해시만 남긴다.
- 공개 이미지 허용 형식은 단일 프레임 PNG/JPEG뿐이다. SVG·GIF·WebP는 전면 차단하며, 확장자를 위장한 형식과 다중 프레임도 ImageIO로 차단한다. GPS 메타데이터도 차단한다.
- OCR 또는 sibling `detailmath-os` 학생명 registry를 읽지 못하거나 registry가 비어 있으면 모든 공개 자산 검사는 fail-closed 된다.
- `DETAILMATH_STUDENT_REGISTRY` 환경변수 override는 스캐너 본 실행에서 거부되고, 격리된 단위 테스트의 명시적 플래그에서만 허용된다.
- `--no-verify` 우회는 금지한다. 회귀 테스트: `python3 scripts/test_precommit_scan.py`
- 전체 tracked tree 수동 검사: `python3 scripts/precommit_scan.py --all-tracked`
- OCR은 저해상도·장식 글꼴·이미지 속 간접 표현을 놓칠 수 있고, 규칙에 없는 새로운 준식별자 조합이나 맥락 추론까지 보장하지 않는다. 자동 게이트 통과 뒤에도 공개 전 사람의 육안 검수를 유지한다.

## GitHub 보호 설정 — 대표 승인 후 외부 설정 필요

`.github/workflows/public-asset-gate.yml`은 macOS에서 전체 tracked tree와 회귀 테스트를 검사한다. 다만 코드만 추가한 상태로는 강제 게이트가 아니다. 다음 GitHub 외부 변경은 권한 변경이므로 대표 승인 후 설정한다.

1. GitHub Environment `public-asset-registry`를 만들고 required reviewer를 지정한 뒤, 그 environment secret `DETAILMATH_STUDENT_REGISTRY_JSON`에 현재 registry JSON을 등록한다. 검토 승인이 나기 전에는 job이 secret에 접근하지 못한다.
2. branch protection에서 `public-asset-gate / scan`을 required status check로 지정하고 direct push를 차단한다.
3. 스캐너와 workflow 변경에는 필수 리뷰를 적용한다. environment job을 승인하기 전에 workflow diff를 먼저 확인해 PR 자체가 검사를 약화시키거나 registry를 유출하는 우회를 막는다. secret이 없거나 fork PR에서 전달되지 않으면 CI는 fail-closed 된다.

위 설정이 확인되기 전까지는 로컬 hook만 존재하므로 “CI 강제 보호 완료”로 판정하지 않는다.
