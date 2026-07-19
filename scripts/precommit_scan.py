#!/usr/bin/env python3
"""Fail-closed public-asset gate for the detailmath-assets repository.

The repository is public.  Every staged path and every staged text/image blob is
checked against the private student-name registry.  Only static PNG/JPEG images
are publishable; SVG, GIF and WebP are intentionally prohibited.

Local hook: /usr/bin/python3 scripts/precommit_scan.py
CI/full tree: /usr/bin/python3 scripts/precommit_scan.py --all-tracked
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
from collections.abc import Callable, Iterable


TEXT_EXT = {".md", ".py", ".sh", ".swift", ".yml", ".yaml"}
STATIC_IMAGE_EXT = {".png", ".jpg", ".jpeg"}
PROHIBITED_PUBLIC_EXT = {".svg", ".gif", ".webp"}
ALLOWED_EXT = TEXT_EXT | STATIC_IMAGE_EXT | PROHIBITED_PUBLIC_EXT
# 확장자 없는 표준 git 관리 파일 — 내용 스캔은 동일하게 통과해야 함.
ALLOWED_BASENAMES = {".gitignore", ".gitattributes"}
EXPECTED_MEDIA_TYPES = {
    ".png": "public.png",
    ".jpg": "public.jpeg",
    ".jpeg": "public.jpeg",
}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_TEXT_BYTES = 2 * 1024 * 1024

ROOT = pathlib.Path(__file__).resolve().parents[1]
OCR_SCRIPT = ROOT / "scripts" / "ocr_scan.swift"
DEFAULT_STUDENT_REGISTRY = (
    ROOT.parent
    / "detailmath-os"
    / "docs"
    / "design"
    / "notion_db_audit_2026-07"
    / "student_name_registry.json"
)
REGISTRY_OVERRIDE_ENV = "DETAILMATH_STUDENT_REGISTRY"
TEST_FLAG_ENV = "DETAILMATH_SCANNER_TESTING"
SAFE_GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C",
    "LC_ALL": "C",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_LFS_SKIP_SMUDGE": "1",
    "GIT_TERMINAL_PROMPT": "0",
}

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
    r"(?<!\d)01[016789][-\s]?\d{3,4}[-\s]?\d{4}(?!\d)",
    r"(?<!\d)\d{6}[-\s]?[1-4]\d{6}(?!\d)",
]

# Paths often use punctuation as a separator, so use a stricter path-specific
# check that also catches phone/identifier digits split across directories.
PATH_PII_PATTERNS = [
    r"(?<!\d)01[016789](?:[-_.\s/]?\d){7,8}(?!\d)",
    r"(?<!\d)\d{6}[-_.\s/]?[1-4]\d{6}(?!\d)",
]

EMAIL_PATTERNS = [
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}(?![A-Za-z0-9.-])",
]

INTERNAL_ID_PATTERNS = [
    r"(?<![A-Za-z0-9])(?:STU|LEAD|DIAG)-[A-Za-z0-9][A-Za-z0-9_-]*(?![A-Za-z0-9_-])",
]

MASKED_IDENTITY_PATTERNS = [
    r"(?<![가-힣A-Za-z])(?:[가-힣][OoXx○〇＊*]{2,}|학생(?:\s|[-_.])*[A-Z])",
]

SMALL_COHORT_PATTERNS = [
    r"(?<!\d)[1-4]\s*(?:명|students?|people|cases?)(?![가-힣A-Za-z0-9])",
    r"(?<![A-Za-z0-9])n\s*(?:(?:=|<=|≤)\s*[1-4]|<\s*[2-5])(?!\d)",
]

SCHOOL_PATTERNS = [
    r"(?:[가-힣A-Za-z0-9]{1,20}(?:초등학교|중학교|고등학교)|[가-힣A-Za-z0-9]{2,20}(?:초|중|고))(?![가-힣A-Za-z0-9])",
    r"\b[A-Za-z0-9][A-Za-z0-9 .'-]{1,30}\s(?:School|Academy)\b",
]
GRADE_PATTERNS = [
    r"(?<!\d)(?:(?:초|중|고)\s*[1-6]\s*(?:학년)?|[1-6]\s*학년)(?!\d)",
    r"\b(?:grade|year)\s*[1-9][0-2]?\b",
]
SCORE_PATTERNS = [
    r"(?<!\d)\d{1,3}\s*(?:점|등급|%|퍼센트)(?!\d)",
    r"\b(?:score|grade)\s*[:=]?\s*\d{1,3}(?:%|\b)",
]
NARRATIVE_SUBJECT_PATTERNS = [
    r"(?:학생(?:\s|[-_.])*[A-Z]|[가-힣][OoXx○〇＊*]{2,}|(?:해당|한|어느)\s*학생(?:은|는|의))",
    r"(?:STU|LEAD|DIAG)-[A-Za-z0-9][A-Za-z0-9_-]*",
]
NARRATIVE_DETAIL_PATTERNS = [
    r"(?:성적|점수|등급|모의고사|내신|진단|상담|취약|약점|향상|하락|올랐|떨어졌|받았|기록)",
    r"\b(?:score|grade|assessment|diagnosis|counseling|improved|declined)\b",
]


def _decode_git_paths(raw: bytes) -> list[str]:
    return [os.fsdecode(part) for part in raw.split(b"\0") if part]


def staged_files() -> list[str]:
    result = subprocess.run(
        [
            "/usr/bin/git",
            "-c", "core.fsmonitor=false",
            "-c", "core.untrackedCache=false",
            "-c", "submodule.recurse=false",
            "diff",
            "--cached",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-filter=ACMRT",
        ],
        capture_output=True,
        env=SAFE_GIT_ENV,
        stdin=subprocess.DEVNULL,
        check=True,
    )
    return _decode_git_paths(result.stdout)


def all_tracked_files() -> list[str]:
    result = subprocess.run(
        [
            "/usr/bin/git", "-c", "core.fsmonitor=false",
            "-c", "core.untrackedCache=false", "-c", "submodule.recurse=false",
            "ls-files", "-z",
        ],
        capture_output=True,
        env=SAFE_GIT_ENV,
        stdin=subprocess.DEVNULL,
        check=True,
    )
    return _decode_git_paths(result.stdout)


def staged_blob(path: str) -> bytes:
    return subprocess.run(
        [
            "/usr/bin/git", "-c", "core.fsmonitor=false",
            "-c", "core.untrackedCache=false", "-c", "submodule.recurse=false",
            "show", f":{path}",
        ],
        capture_output=True,
        env=SAFE_GIT_ENV,
        stdin=subprocess.DEVNULL,
        check=True,
    ).stdout


def committed_blob(path: str) -> bytes:
    return subprocess.run(
        [
            "/usr/bin/git", "-c", "core.fsmonitor=false",
            "-c", "core.untrackedCache=false", "-c", "submodule.recurse=false",
            "show", f"HEAD:{path}",
        ],
        capture_output=True,
        env=SAFE_GIT_ENV,
        stdin=subprocess.DEVNULL,
        check=True,
    ).stdout


def _registry_path(*, allow_test_override: bool = False) -> pathlib.Path:
    override = os.environ.get(REGISTRY_OVERRIDE_ENV)
    if not override:
        return DEFAULT_STUDENT_REGISTRY
    if not allow_test_override or os.environ.get(TEST_FLAG_ENV) != "1":
        raise RuntimeError(
            "학생명 registry 환경변수 override는 격리된 단위 테스트에서만 허용됩니다"
        )
    return pathlib.Path(override)


def load_student_names(*, allow_test_override: bool = False) -> list[str]:
    registry = _registry_path(allow_test_override=allow_test_override)
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError, TypeError) as exc:
        raise RuntimeError(
            "학생명 registry를 읽을 수 없어 공개 자산 검사를 차단합니다"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError("학생명 registry 형식이 잘못되어 공개 자산 검사를 차단합니다")

    names: set[str] = set()
    for section_name in ("confirmed_students", "departed_students_pending"):
        section = data.get(section_name)
        if not isinstance(section, dict):
            raise RuntimeError(
                "학생명 registry 필수 구역이 잘못되어 공개 자산 검사를 차단합니다"
            )
        for row in section.values():
            if not isinstance(row, dict):
                raise RuntimeError(
                    "학생명 registry 학생 행이 잘못되어 공개 자산 검사를 차단합니다"
                )
            variants = row.get("variants", [])
            if not isinstance(variants, list):
                raise RuntimeError(
                    "학생명 registry 별칭 목록이 잘못되어 공개 자산 검사를 차단합니다"
                )
            for value in [row.get("canonical"), *variants]:
                if isinstance(value, str) and len(value.strip()) >= 2:
                    names.add(unicodedata.normalize("NFC", value.strip()))
    if not names:
        raise RuntimeError("학생명 registry가 비어 있어 공개 자산 검사를 차단합니다")
    return sorted(names, key=len, reverse=True)


def _normalized_candidates(text: str) -> list[str]:
    """Return normalized and URL-decoded views without logging their contents."""
    candidates: list[str] = []
    value = text
    for _ in range(3):
        value = unicodedata.normalize("NFC", value)
        if value not in candidates:
            candidates.append(value)
        decoded = urllib.parse.unquote(value)
        if decoded == value:
            break
        value = decoded
    return candidates


def _matches_any(patterns: list[str], candidate: str) -> bool:
    return any(re.search(pattern, candidate, flags=re.IGNORECASE) for pattern in patterns)


def _nearby_signal(candidate: str, pattern_groups: list[list[str]], span: int = 160) -> bool:
    """Require one match per group in one short line/sentence-sized chunk."""
    chunks = re.split(r"[\n\r.!?。]+", candidate)
    for chunk in chunks:
        matches = []
        for patterns in pattern_groups:
            group_match = next(
                (
                    re.search(pattern, chunk, flags=re.IGNORECASE)
                    for pattern in patterns
                    if re.search(pattern, chunk, flags=re.IGNORECASE)
                ),
                None,
            )
            if group_match is None:
                break
            matches.append(group_match)
        if len(matches) == len(pattern_groups):
            starts = [match.start() for match in matches]
            if max(starts) - min(starts) <= span:
                return True
    return False


def sensitive_labels(
    text: str,
    student_names: list[str] | None = None,
    *,
    path_mode: bool = False,
) -> set[str]:
    labels: set[str] = set()
    candidates = _normalized_candidates(text)
    pii_patterns = [*PII_PATTERNS, *(PATH_PII_PATTERNS if path_mode else [])]
    if any(
        re.search(pattern, candidate, flags=re.IGNORECASE)
        for pattern in SECRET_PATTERNS
        for candidate in candidates
    ):
        labels.add("시크릿")
    if any(
        re.search(pattern, candidate)
        for pattern in pii_patterns
        for candidate in candidates
    ):
        labels.add("PII")
    if student_names and any(
        name.casefold() in candidate.casefold()
        for name in student_names
        for candidate in candidates
    ):
        labels.add("학생명")
    if any(_matches_any(EMAIL_PATTERNS, candidate) for candidate in candidates):
        labels.add("이메일")
    if any(_matches_any(INTERNAL_ID_PATTERNS, candidate) for candidate in candidates):
        labels.add("내부ID")
    if any(_matches_any(MASKED_IDENTITY_PATTERNS, candidate) for candidate in candidates):
        labels.add("가림식별자")
    if any(_matches_any(SMALL_COHORT_PATTERNS, candidate) for candidate in candidates):
        labels.add("소수집단")
    if any(
        _nearby_signal(candidate, [SCHOOL_PATTERNS, GRADE_PATTERNS, SCORE_PATTERNS])
        for candidate in candidates
    ):
        labels.add("준식별자")
    if any(
        _nearby_signal(candidate, [NARRATIVE_SUBJECT_PATTERNS, NARRATIVE_DETAIL_PATTERNS])
        for candidate in candidates
    ):
        labels.add("개별서술")
    return labels


def safe_path_display(path: str, path_labels: set[str] | None = None) -> str:
    has_control = any(ord(char) < 32 or ord(char) == 127 for char in path)
    if path_labels or has_control:
        digest = hashlib.sha256(os.fsencode(path)).hexdigest()[:12]
        return f"path_sha256:{digest}"
    return path


def inspect_raster_images(
    images: list[tuple[str, bytes]], student_names: list[str]
) -> list[str]:
    if not images:
        return []
    with tempfile.TemporaryDirectory(prefix="detailmath-assets-ocr-") as temp_dir:
        staged_paths: list[str] = []
        originals: dict[str, str] = {}
        for index, (original, blob) in enumerate(images):
            display = safe_path_display(
                original, sensitive_labels(original, student_names, path_mode=True)
            )
            if len(blob) > MAX_IMAGE_BYTES:
                raise RuntimeError(f"이미지 용량 상한 초과: {display}")
            suffix = pathlib.Path(original).suffix.lower()
            staged = pathlib.Path(temp_dir) / f"{index}{suffix}"
            staged.write_bytes(blob)
            staged.chmod(0o600)
            staged_paths.append(str(staged))
            originals[str(staged)] = original

        result = subprocess.run(
            ["/usr/bin/swift", str(OCR_SCRIPT), *staged_paths],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError("이미지 OCR/실형식 검사를 완료하지 못했습니다")
        try:
            rows = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise RuntimeError("이미지 OCR 결과를 검증할 수 없습니다") from exc
        if not isinstance(rows, list) or len(rows) != len(images):
            raise RuntimeError("이미지 OCR 결과 수가 입력과 일치하지 않습니다")

        errors: list[str] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise RuntimeError("이미지 OCR 결과 행 형식이 잘못되었습니다")
            path = row.get("path")
            if not isinstance(path, str) or path not in originals or path in seen:
                raise RuntimeError("이미지 OCR 경로를 입력과 대조할 수 없습니다")
            seen.add(path)
            original = originals[path]
            path_labels = sensitive_labels(original, student_names, path_mode=True)
            display = safe_path_display(original, path_labels)
            text = row.get("text")
            metadata = row.get("metadata")
            has_gps = row.get("hasGPS")
            media_type = row.get("mediaType")
            frame_count = row.get("frameCount")
            if (
                not isinstance(text, str)
                or not isinstance(metadata, str)
                or not isinstance(has_gps, bool)
                or not isinstance(media_type, str)
                or not isinstance(frame_count, int)
            ):
                raise RuntimeError("이미지 OCR 결과 필드 형식이 잘못되었습니다")

            suffix = pathlib.Path(original).suffix.lower()
            if media_type != EXPECTED_MEDIA_TYPES.get(suffix):
                errors.append(f"[실형식] {display} — 확장자와 이미지 실형식 불일치")
            if frame_count != 1:
                errors.append(f"[애니메이션] {display} — 단일 프레임이 아니므로 차단")
            if has_gps:
                errors.append(f"[GPS] {display} — 위치 메타데이터 발견")
            combined = f"{text}\n{metadata}"
            for label in sorted(sensitive_labels(combined, student_names)):
                errors.append(f"[{label}] {display} — 이미지 픽셀/메타데이터에서 발견")

        if seen != set(staged_paths):
            raise RuntimeError("일부 이미지 OCR 결과가 누락되었습니다")
        return errors


def scan_files(paths: Iterable[str], blob_loader: Callable[[str], bytes]) -> list[str]:
    files = list(paths)
    if not files:
        return []
    student_names = load_student_names()
    errors: list[str] = []
    raster_images: list[tuple[str, bytes]] = []

    for path in files:
        path_labels = sensitive_labels(path, student_names, path_mode=True)
        display = safe_path_display(path, path_labels)
        for label in sorted(path_labels):
            errors.append(f"[{label}] {display} — staged 경로/파일명에서 발견")

        ext = pathlib.Path(path).suffix.lower()
        if ext not in ALLOWED_EXT and pathlib.Path(path).name not in ALLOWED_BASENAMES:
            errors.append(f"[확장자] {display} — 공개 저장소 허용 목록 밖")
            continue

        try:
            blob = blob_loader(path)
        except (OSError, subprocess.CalledProcessError):
            errors.append(f"[읽기 실패] {display} — Git blob을 검사할 수 없음")
            continue

        if ext in TEXT_EXT or ext == ".svg":
            if len(blob) > MAX_TEXT_BYTES:
                errors.append(f"[용량] {display} — 텍스트 검사 상한 초과")
            else:
                try:
                    text = blob.decode("utf-8", errors="strict")
                except UnicodeDecodeError:
                    errors.append(f"[인코딩] {display} — UTF-8 텍스트가 아니므로 차단")
                else:
                    for label in sorted(sensitive_labels(text, student_names)):
                        errors.append(f"[{label}] {display} — 텍스트 내용에서 발견")

        if ext in PROHIBITED_PUBLIC_EXT:
            errors.append(
                f"[포맷 금지] {display} — SVG/GIF/WebP는 공개 자산에서 전면 차단"
            )
        elif ext in STATIC_IMAGE_EXT:
            raster_images.append((path, blob))

    try:
        errors.extend(inspect_raster_images(raster_images, student_names))
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        errors.append(f"[이미지 검사 실패] {exc}")
    return errors


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PUBLIC asset fail-closed scanner")
    parser.add_argument(
        "--all-tracked",
        action="store_true",
        help="CI용: HEAD의 모든 tracked blob을 검사",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.all_tracked:
            errors = scan_files(all_tracked_files(), committed_blob)
        else:
            errors = scan_files(staged_files(), staged_blob)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        errors = [f"[게이트 초기화 실패] {exc}"]

    if errors:
        print("✗ public-asset gate 차단 (이 저장소는 PUBLIC):", file=sys.stderr)
        for error in errors:
            print("  " + error, file=sys.stderr)
        print("  우회 커밋 금지: 원본을 수정하고 다시 검사하세요.", file=sys.stderr)
        return 1
    print("✓ precommit_scan: 공개 저장소 게이트 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
