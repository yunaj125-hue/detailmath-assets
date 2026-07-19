#!/usr/bin/env python3
"""Regression tests for the public-asset fail-closed scanner."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
from unittest import mock

import precommit_scan


FAKE_STUDENT = "ALPHA_STUDENT"


def _write_registry(directory: str, *, empty: bool = False) -> str:
    path = os.path.join(directory, "registry.json")
    data = {
        "confirmed_students": {} if empty else {
            "STU" + "-TEST": {
                "canonical": FAKE_STUDENT,
                "variants": ["ALPHA_ALIAS"],
            },
        },
        "departed_students_pending": {},
    }
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file)
    return path


def _load_test_names(path: str) -> list[str]:
    with mock.patch.dict(
        os.environ,
        {
            precommit_scan.REGISTRY_OVERRIDE_ENV: path,
            precommit_scan.TEST_FLAG_ENV: "1",
        },
        clear=False,
    ):
        return precommit_scan.load_student_names(allow_test_override=True)


def test_sensitive_labels_and_path_decoding() -> None:
    phone = "010-" + "1234-" + "5678"
    token = "sk-" + ("A" * 24)
    assert precommit_scan.sensitive_labels("ordinary copy") == set()
    assert precommit_scan.sensitive_labels(phone) == {"PII"}
    assert precommit_scan.sensitive_labels(FAKE_STUDENT, [FAKE_STUDENT]) == {"학생명"}
    assert precommit_scan.sensitive_labels(token) == {"시크릿"}
    assert precommit_scan.sensitive_labels(
        "cards/010_1234_5678.png", path_mode=True
    ) == {"PII"}
    assert precommit_scan.sensitive_labels(
        "cards/ALPHA%5FSTUDENT.png", [FAKE_STUDENT], path_mode=True
    ) == {"학생명"}


def test_extended_identity_and_quasi_identifier_signals() -> None:
    internal_id = "STU" + "-TEST0001"
    email = "student" + "@" + "example.test"
    masked = "학생 " + "A"
    cohort = "3" + "명"
    labels = precommit_scan.sensitive_labels(
        " ".join([internal_id, email, masked, cohort])
    )
    assert labels == {"내부ID", "이메일", "가림식별자", "소수집단"}
    assert precommit_scan.sensitive_labels("n" + "<" + "5") == {"소수집단"}
    for prefix in ("STU", "LEAD", "DIAG"):
        assert precommit_scan.sensitive_labels(prefix + "-1") == {"내부ID"}

    quasi = "대치" + "중 " + "3" + "학년 수학 " + "92" + "점"
    assert precommit_scan.sensitive_labels(quasi) == {"준식별자"}

    narrative = "학생 " + "A" + "는 최근 모의고사 점수가 하락했다"
    assert precommit_scan.sensitive_labels(narrative) == {"가림식별자", "개별서술"}

    masked_initials = "김" + ("O" * 2)
    assert precommit_scan.sensitive_labels(masked_initials) == {"가림식별자"}


def test_registry_override_is_test_only() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        registry = _write_registry(temp_dir)
        with mock.patch.dict(
            os.environ,
            {precommit_scan.REGISTRY_OVERRIDE_ENV: registry},
            clear=False,
        ):
            os.environ.pop(precommit_scan.TEST_FLAG_ENV, None)
            try:
                precommit_scan.load_student_names()
            except RuntimeError:
                pass
            else:
                raise AssertionError("production scanner accepted a registry override")

        with mock.patch.dict(
            os.environ,
            {
                precommit_scan.REGISTRY_OVERRIDE_ENV: registry,
                precommit_scan.TEST_FLAG_ENV: "1",
            },
            clear=False,
        ):
            try:
                precommit_scan.load_student_names()
            except RuntimeError:
                pass
            else:
                raise AssertionError("main scanner accepted a test-only override")

        assert _load_test_names(registry) == [FAKE_STUDENT, "ALPHA_ALIAS"]

        empty_registry = _write_registry(temp_dir, empty=True)
        try:
            _load_test_names(empty_registry)
        except RuntimeError:
            pass
        else:
            raise AssertionError("empty registry must fail closed")


def test_path_and_text_names_are_scanned() -> None:
    blobs = {
        f"cards/{FAKE_STUDENT}.png": b"not-an-image",
        "notes.md": f"internal result for {FAKE_STUDENT}".encode(),
    }
    with mock.patch.object(precommit_scan, "load_student_names", return_value=[FAKE_STUDENT]), \
         mock.patch.object(precommit_scan, "inspect_raster_images", return_value=[]):
        errors = precommit_scan.scan_files(blobs, blobs.__getitem__)
    assert any("staged 경로/파일명" in error and "[학생명]" in error for error in errors)
    assert any("텍스트 내용" in error and "[학생명]" in error for error in errors)
    assert all(FAKE_STUDENT not in error for error in errors)


def test_phone_token_and_student_paths_are_redacted() -> None:
    phone_path = "cards/010_" + "1234_" + "5678.md"
    token_path = "cards/sk-" + ("B" * 24) + ".md"
    student_path = f"cards/{FAKE_STUDENT}.md"
    email_path = "cards/person" + "@" + "example.test.md"
    internal_id_path = "cards/STU" + "-TEST0001.md"
    masked_path = "cards/학생_" + "A.md"
    cohort_path = "cards/" + "3" + "명.md"
    blobs = {
        path: b"safe"
        for path in (
            phone_path,
            token_path,
            student_path,
            email_path,
            internal_id_path,
            masked_path,
            cohort_path,
        )
    }
    with mock.patch.object(precommit_scan, "load_student_names", return_value=[FAKE_STUDENT]):
        errors = precommit_scan.scan_files(blobs, blobs.__getitem__)
    assert any("[PII]" in error for error in errors)
    assert any("[시크릿]" in error for error in errors)
    assert any("[학생명]" in error for error in errors)
    assert any("[이메일]" in error for error in errors)
    assert any("[내부ID]" in error for error in errors)
    assert any("[가림식별자]" in error for error in errors)
    assert any("[소수집단]" in error for error in errors)
    assert all(path not in "\n".join(errors) for path in blobs)


def test_svg_gif_and_webp_are_prohibited() -> None:
    blobs = {
        "cards/vector.svg": f"<svg><text>{FAKE_STUDENT}</text></svg>".encode(),
        "cards/motion.gif": b"GIF89a",
        "cards/motion.webp": b"RIFFxxxxWEBP",
    }
    with mock.patch.object(precommit_scan, "load_student_names", return_value=[FAKE_STUDENT]), \
         mock.patch.object(precommit_scan, "inspect_raster_images", return_value=[]):
        errors = precommit_scan.scan_files(blobs, blobs.__getitem__)
    assert sum("[포맷 금지]" in error for error in errors) == 3
    assert any("[학생명]" in error and "vector.svg" in error for error in errors)


def test_disguised_or_animated_raster_is_blocked() -> None:
    def fake_ocr(command, **_kwargs):
        paths = command[2:]
        rows = []
        for path in paths:
            rows.append({
                "path": path,
                "text": "",
                "metadata": "{}",
                "hasGPS": False,
                "mediaType": "org.webmproject.webp",
                "frameCount": 2,
            })
        return subprocess.CompletedProcess(command, 0, json.dumps(rows), "")

    with mock.patch.object(precommit_scan.subprocess, "run", side_effect=fake_ocr):
        errors = precommit_scan.inspect_raster_images(
            [("cards/static.png", b"fake")], [FAKE_STUDENT]
        )
    assert any("[실형식]" in error for error in errors)
    assert any("[애니메이션]" in error for error in errors)


def test_main_fails_closed_without_leaking_sensitive_path() -> None:
    sensitive_path = f"cards/{FAKE_STUDENT}.md"
    stderr = io.StringIO()
    with mock.patch.object(precommit_scan, "staged_files", return_value=[sensitive_path]), \
         mock.patch.object(precommit_scan, "staged_blob", return_value=b"safe"), \
         mock.patch.object(precommit_scan, "load_student_names", return_value=[FAKE_STUDENT]), \
         contextlib.redirect_stderr(stderr):
        assert precommit_scan.main([]) == 1
    output = stderr.getvalue()
    assert "path_sha256:" in output
    assert FAKE_STUDENT not in output


def test_all_tracked_mode_uses_committed_blobs() -> None:
    with mock.patch.object(precommit_scan, "all_tracked_files", return_value=["README.md"]), \
         mock.patch.object(precommit_scan, "committed_blob", return_value=b"public copy"), \
         mock.patch.object(precommit_scan, "load_student_names", return_value=[FAKE_STUDENT]):
        assert precommit_scan.main(["--all-tracked"]) == 0


def main() -> None:
    test_sensitive_labels_and_path_decoding()
    test_extended_identity_and_quasi_identifier_signals()
    test_registry_override_is_test_only()
    test_path_and_text_names_are_scanned()
    test_phone_token_and_student_paths_are_redacted()
    test_svg_gif_and_webp_are_prohibited()
    test_disguised_or_animated_raster_is_blocked()
    test_main_fails_closed_without_leaking_sensitive_path()
    test_all_tracked_mode_uses_committed_blobs()
    print("public asset scanner tests: PASS")


if __name__ == "__main__":
    main()
