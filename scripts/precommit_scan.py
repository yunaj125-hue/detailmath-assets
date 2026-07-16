#!/usr/bin/env python3
"""detailmath-assets pre-commit 스캐너 — 이 저장소는 GitHub Public이다.

원칙(2026-07-16 대표 확정): 이 저장소에는 "인스타 등 공개 채널에 게시할 이미지"만 둔다.
  1) 허용 확장자 화이트리스트 밖 파일 차단 (이미지 + md + 이 스크립트)
  2) 텍스트 파일에서 시크릿/토큰 패턴 차단
  3) 텍스트 파일에서 PII 패턴(전화번호·주민번호 형태) 차단
설치: bash scripts/install_hook.sh  (clone마다 1회 — hook은 git으로 동기화되지 않음)
"""
import re
import subprocess
import sys

ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".md", ".py", ".sh"}

SECRET_PATTERNS = [
    r"ntn_[A-Za-z0-9]{20,}",
    r"secret_[A-Za-z0-9]{20,}",
    r"sk-[A-Za-z0-9_-]{20,}",
    r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"xox[bapr]-[A-Za-z0-9-]{10,}",
    r"eyJhbGciOiJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
    r"(TOKEN|SECRET|API_KEY|PASSWORD)\s*[:=]\s*['\"]?[A-Za-z0-9+/_-]{20,}",
]

PII_PATTERNS = [
    r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}",   # 휴대폰
    r"\d{6}[-\s]?[1-4]\d{6}",                 # 주민등록번호 형태
]


def staged_files():
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [f for f in out.splitlines() if f.strip()]


def main() -> int:
    errors = []
    for f in staged_files():
        ext = ("." + f.rsplit(".", 1)[-1].lower()) if "." in f else ""
        if ext not in ALLOWED_EXT:
            errors.append(f"[확장자] {f} — 공개 저장소 허용 목록({sorted(ALLOWED_EXT)}) 밖")
            continue
        if ext in {".md", ".py", ".sh", ".svg"}:
            try:
                blob = subprocess.run(
                    ["git", "show", f":{f}"], capture_output=True, text=True, check=True,
                ).stdout
            except subprocess.CalledProcessError:
                continue
            for pat in SECRET_PATTERNS:
                m = re.search(pat, blob)
                if m:
                    errors.append(f"[시크릿] {f} — 패턴 {pat!r} 매치")
            for pat in PII_PATTERNS:
                if re.search(pat, blob):
                    errors.append(f"[PII] {f} — 전화번호/주민번호 형태 발견")
    if errors:
        print("✗ pre-commit 차단 (이 저장소는 PUBLIC):", file=sys.stderr)
        for e in errors:
            print("  " + e, file=sys.stderr)
        print("  우회가 정말 필요하면: git commit --no-verify (대표 판단 하에만)", file=sys.stderr)
        return 1
    print("✓ precommit_scan: 공개 저장소 게이트 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
