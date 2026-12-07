"""End-to-end evidence import acceptance with disposable Git repositories."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("manual-review", "static-audit", "data-validation", "reproduction")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


@pytest.fixture
def evidence_case(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")
    specs = root / "specs/repository"
    specs.mkdir(parents=True)
    definitions = "\n".join(
        f"### FIX-{i:03} — Behavior {i}\n\nThe fixture MUST meet criterion {i}.\n"
        for i in range(1, 5)
    )
    criteria = "\n".join(
        f"- FIX-{i:03}: Method: {method} — Verify criterion {i}."
        for i, method in enumerate(METHODS, 1)
    )
    (specs / "fixture.md").write_text(
        "# Fixture\n\nSpec category: Repository\n\n"
        "## Objective\n\nFixture.\n\n## Scope\n\nFixture.\n\n"
        f"## Requirements\n\n{definitions}\n## Acceptance Criteria\n\n{criteria}\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    (root / "test_fixture.py").write_text("def test_internal(): pass\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "fixture")
    commit = git(root, "rev-parse", "HEAD")
    bundle = tmp_path / "evidence"
    bundle.mkdir()
    log = bundle / "actual.txt"
    log.write_text("Synthetic verification outcome for the importer test.\n")
    records = [
        {
            "requirement": f"FIX-{i:03}",
            "spec_path": "specs/repository/fixture.md",
            "method": method,
            "criterion": f"Verify criterion {i}.",
            "status": "PASS",
            "executed_commit": commit,
            "verification_id": f"fixture-{i}",
            "procedure": "Synthetic review procedure",
            "environment": "Disposable fixture",
            "observed_result": "Synthetic observed outcome",
            "limitations": "Fixture only",
            "verifier": "Fixture executor",
            "reviewer": "Fixture independent reviewer",
            "review_basis": "Fixture reviewed artifact and criterion",
            "files": [{"path": "actual.txt", "sha256": sha(log.read_bytes())}],
        }
        for i, method in enumerate(METHODS, 1)
    ]
    return (
        root,
        bundle,
        {"schema_version": 1, "subject_commit": commit, "records": records},
    )


def run_import(case, *, pin=True, strict=False, corrupt_pin=False):
    root, bundle, manifest = case
    path = bundle / "evidence.json"
    data = json.dumps(manifest).encode()
    path.write_bytes(data)
    report = bundle / "report.json"
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "tools.repo_audit.traceability",
        f"--traceability-report={report}",
        f"--non-test-evidence={path}",
    ]
    if pin:
        args.append(
            "--reviewed-evidence-sha256=" + ("0" * 64 if corrupt_pin else sha(data))
        )
    if strict:
        args.append("--require-complete-verification")
    result = subprocess.run(
        args,
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert report.is_file(), result.stdout + result.stderr
    return result, json.loads(report.read_text())


@pytest.mark.requirement("SPEC-021", "SPEC-023", "SPEC-024")
def test_reviewed_evidence_integrates_four_methods(evidence_case):
    result, report = run_import(evidence_case, strict=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert report["counts"] == {"A": 4, "T": 4, "E": 4, "V": 4}
    for row in report["requirements"].values():
        criterion = row["criteria"][0]
        assert criterion["status"] == "PASS"
        assert criterion["evidence"]["verification_id"].startswith("fixture-")
    assert report["non_test_evidence"]["reviewed_manifest_sha256"]


@pytest.mark.requirement("SPEC-021", "SPEC-023")
@pytest.mark.parametrize(
    ("defect", "diagnostic"),
    [
        ("no_pin", "reviewed evidence SHA-256"),
        ("bad_pin", "manifest SHA-256 mismatch"),
        ("stale", "subject commit mismatch"),
        ("dirty", "clean candidate"),
        ("criterion", "unknown criterion"),
        ("unknown", "unknown criterion"),
        ("method", "unknown criterion"),
        ("duplicate", "duplicate evidence"),
        ("self_review", "independent reviewer"),
        ("missing_artifact", "evidence artifact"),
        ("hash", "artifact SHA-256 mismatch"),
        ("unsafe", "unsafe evidence path"),
        ("symlink", "unsafe evidence path"),
        ("bad_commit", "executed commit"),
        ("empty_basis", "review_basis"),
        ("na", "unsupported evidence status"),
    ],
)
def test_invalid_evidence_never_counts_as_pass(evidence_case, defect, diagnostic):
    root, bundle, manifest = evidence_case
    row = manifest["records"][0]
    if defect == "stale":
        manifest["subject_commit"] = "0" * 40
    elif defect == "dirty":
        (root / "test_fixture.py").write_text("def test_internal(): assert True\n")
    elif defect == "criterion":
        row["criterion"] = "Different criterion."
    elif defect == "unknown":
        row["requirement"] = "FIX-999"
    elif defect == "method":
        row["method"] = "pytest"
    elif defect == "duplicate":
        manifest["records"].append(row.copy())
    elif defect == "self_review":
        row["reviewer"] = row["verifier"]
    elif defect == "missing_artifact":
        (bundle / "actual.txt").unlink()
    elif defect == "hash":
        (bundle / "actual.txt").write_text("Modified evidence")
    elif defect == "unsafe":
        row["files"][0]["path"] = "../repo/test_fixture.py"
    elif defect == "symlink":
        target = bundle / "actual.txt"
        target.rename(bundle / "other.txt")
        target.symlink_to(bundle / "other.txt")
    elif defect == "bad_commit":
        row["executed_commit"] = "0" * 40
    elif defect == "empty_basis":
        row["review_basis"] = ""
    elif defect == "na":
        row["status"] = "NOT_APPLICABLE"
    result, report = run_import(
        evidence_case, pin=defect != "no_pin", corrupt_pin=defect == "bad_pin"
    )
    assert result.returncode != 0
    assert diagnostic in result.stdout + result.stderr
    assert report["counts"]["V"] == 0
    assert report["counts"]["E"] == 0


@pytest.mark.requirement("SPEC-023", "SPEC-024")
@pytest.mark.parametrize("status", ["FAIL", "BLOCKED", "NOT_RUN", "UNVERIFIED"])
def test_nonpass_evidence_retains_status(evidence_case, status):
    _, _, manifest = evidence_case
    manifest["records"][0]["status"] = status
    result, report = run_import(evidence_case, strict=True)
    assert result.returncode != 0
    assert report["counts"] == {
        "A": 4,
        "T": 4,
        "E": 4 if status == "FAIL" else 3,
        "V": 3,
    }
    assert report["requirements"]["FIX-001"]["criteria"][0]["status"] == status


@pytest.mark.requirement("SPEC-023", "SPEC-024")
def test_missing_evidence_cannot_pass_complete_verification(evidence_case):
    _, _, manifest = evidence_case
    manifest["records"].pop()
    result, report = run_import(evidence_case, strict=True)
    assert result.returncode != 0
    assert report["counts"] == {"A": 4, "T": 4, "E": 3, "V": 3}
    assert report["requirements"]["FIX-004"]["criteria"][0]["status"] == "NOT_RUN"
    assert "Incomplete mandatory verification" in result.stdout
