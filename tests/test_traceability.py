"""Integration tests for the repository-wide traceability gate."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

SPEC = """# Fixture

Spec category: Repository

## Objective

Test traceability.

## Scope

Fixture.

## Requirements

### FIX-001 — Direct behavior

The fixture MUST pass.

### FIX-002 — Scenario behavior

The fixture MUST pass.

### FIX-003 — Human review

The fixture MUST be reviewed.

### FIX-004 — Retired identity

Status: RETIRED

Reason: Superseded.

## Acceptance Criteria

- FIX-001: Method: pytest — Verify direct behavior.
- FIX-002: Method: gherkin — Verify scenario behavior.
- FIX-003: Method: manual-review — Review actual evidence.
"""

FEATURE = """@FIX-002
Feature: Multiple rows
  Rule: Fixture
    Scenario Outline: Value <value>
      Given value <value>
      Examples:
        | value |
        | one   |
        | two   |
"""
BIND = """from pytest_bdd import given, scenario
@scenario("features/repository/other.feature", "Value <value>")
def test_rows():
    pass
@given("value one")
@given("value two")
def step():
    pass
"""


def run_case(
    tmp_path,
    tests,
    feature=None,
    *,
    strict=False,
    extra_args=(),
    feature_path="features/repository/other.feature",
):
    (tmp_path / "conftest.py").write_text(
        (ROOT / "tests/conftest.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    specs = tmp_path / "specs/repository"
    specs.mkdir(parents=True)
    (specs / "fixture.md").write_text(SPEC, encoding="utf-8")
    if feature is not None:
        path = tmp_path / feature_path
        path.parent.mkdir(parents=True)
        path.write_text(feature, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    requirement(*ids): formal Requirement references\n",
        encoding="utf-8",
    )
    (tmp_path / "test_fixture.py").write_text(tests, encoding="utf-8")
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--strict-markers",
        "--verify-scenarios",
        "--traceability-report=trace.json",
        *extra_args,
    ]
    if strict:
        args.append("--require-complete-traceability")
    result = subprocess.run(
        args,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    return result


@pytest.mark.requirement("SPEC-019", "SPEC-020", "SPEC-022", "SPEC-024")
def test_general_traceability_outline_and_metrics(tmp_path):
    result = run_case(
        tmp_path,
        BIND
        + '\nimport pytest\n@pytest.mark.requirement("FIX-001")\ndef test_direct(): pass\n',
        FEATURE,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "trace.json").read_text())
    assert report["counts"] == {"A": 3, "T": 3, "E": 2, "V": 2}
    assert report["requirements"]["FIX-003"]["criteria"][0]["status"] == "NOT_RUN"
    assert report["scenario_counts"] == {"expected": 2, "passed": 2}


@pytest.mark.requirement("SPEC-020", "SPEC-022")
@pytest.mark.parametrize("ident", ["FIX-999", "FIX-004"])
def test_reject_invalid_direct_reference(tmp_path, ident):
    result = run_case(
        tmp_path,
        f'import pytest\n@pytest.mark.requirement("{ident}")\ndef test_direct(): pass\n',
    )
    assert result.returncode != 0
    assert ident in result.stdout + result.stderr


@pytest.mark.requirement("SPEC-019", "SPEC-022")
def test_reject_unknown_feature_reference(tmp_path):
    result = run_case(tmp_path, BIND, FEATURE.replace("@FIX-002", "@FIX-999"))
    assert result.returncode != 0
    assert "FIX-999" in result.stdout + result.stderr


@pytest.mark.requirement("SPEC-023", "SPEC-024")
@pytest.mark.parametrize(
    "body",
    [
        '@pytest.mark.skip(reason="fixture")\ndef test_direct(): pass',
        '@pytest.mark.xfail(reason="fixture")\ndef test_direct(): assert False',
        '@pytest.mark.xfail(reason="fixture")\ndef test_direct(): pass',
        "def test_direct(): assert False",
    ],
)
def test_nonpassing_test_never_counts_as_verified(tmp_path, body):
    result = run_case(
        tmp_path,
        'import pytest\n@pytest.mark.requirement("FIX-001")\n' + body + "\n",
    )
    report = json.loads((tmp_path / "trace.json").read_text())
    assert report["counts"]["V"] == 0
    assert report["requirements"]["FIX-001"]["criteria"][0]["status"] != "PASS"
    assert result.returncode != 0


@pytest.mark.requirement("SPEC-018", "SPEC-022")
def test_strict_traceability_rejects_unmapped_criterion(tmp_path):
    result = run_case(tmp_path, "def test_ordinary(): pass\n", strict=True)
    assert result.returncode != 0
    report = json.loads((tmp_path / "trace.json").read_text())
    assert report["counts"]["T"] == 1
    assert report["requirements"]["FIX-001"]["criteria"][0]["mapped"] is False


@pytest.mark.requirement("SPEC-019", "SPEC-023")
def test_general_guard_rejects_deselected_outline_row(tmp_path):
    result = run_case(tmp_path, BIND, FEATURE, extra_args=("-k", "one"))
    assert result.returncode != 0
    report = json.loads((tmp_path / "trace.json").read_text())
    assert report["scenario_counts"] == {"expected": 2, "passed": 1}


@pytest.mark.requirement("SPEC-019", "SPEC-020", "ARCH-030", "SPEC-014")
@pytest.mark.parametrize("omit_row", [False, True])
def test_framework_scope_verifies_local_scenarios(tmp_path, omit_row):
    root = tmp_path
    specs = root / "specs/repository"
    specs.mkdir(parents=True)
    (specs / "fixture.md").write_text(SPEC, encoding="utf-8")
    shared = root / "features/repository"
    shared.mkdir(parents=True)
    (shared / "other.feature").write_text(FEATURE, encoding="utf-8")
    fw = root / "frameworks/fixture"
    features = fw / "features"
    features.mkdir(parents=True)
    (features / "local.feature").write_text(FEATURE, encoding="utf-8")
    (fw / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (fw / "test_local.py").write_text(
        BIND.replace("features/repository/other.feature", "features/local.feature"),
        encoding="utf-8",
    )
    args = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "tools.repo_audit.traceability",
        "-q",
        "--strict-markers",
        "--verify-scenarios",
        f"--traceability-repository={root}",
        "--traceability-framework=fixture",
        "--traceability-report=trace.json",
    ]
    if omit_row:
        args += ["-k", "one"]
    result = subprocess.run(
        args,
        cwd=fw,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    report = json.loads((fw / "trace.json").read_text())
    assert report["scenario_counts"] == {
        "expected": 2,
        "passed": 1 if omit_row else 2,
    }, result.stdout + result.stderr + json.dumps(report, indent=2)
    assert report["framework"] == "fixture"
    assert result.returncode == (1 if omit_row else 0), result.stdout + result.stderr


@pytest.mark.requirement("ARCH-030", "SPEC-014")
def test_colocated_lib_feature_collection(tmp_path):
    feature_path = "libs/fixture/features/local.feature"
    result = run_case(
        tmp_path,
        BIND.replace("features/repository/other.feature", feature_path),
        FEATURE,
        feature_path=feature_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "trace.json").read_text())
    assert report["scenario_counts"] == {"expected": 2, "passed": 2}
    assert all(row["case"][0] == feature_path for row in report["scenarios"])


@pytest.mark.requirement("SPEC-022", "SPEC-023", "SPEC-024")
@pytest.mark.parametrize(
    "defect",
    [None, "missing", "failed", "commit", "attempt", "scope", "lock", "duplicate"],
)
def test_framework_runner_combines_candidate_traceability(
    tmp_path, monkeypatch, defect
):
    import hashlib
    from types import SimpleNamespace

    from tools.repo_audit import framework_verification
    from tools.repo_audit.traceability import load_inventory

    framework = tmp_path / "frameworks/demo"
    framework.mkdir(parents=True)
    (framework / "framework.yaml").touch()
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs/fixture.md").write_text(
        SPEC.replace("Method: gherkin", "Method: pytest"), encoding="utf-8"
    )
    for directory in (tmp_path, framework):
        (directory / "uv.lock").touch()
    requirements, criteria, _ = load_inventory(tmp_path)
    commit = "a" * 40
    monkeypatch.setenv("QF_VERIFICATION_RUN", "123:1")
    monkeypatch.setenv("QF_ROOT_TRACEABILITY_REPORT", str(tmp_path / "root.json"))
    subject = {
        "commit": commit,
        "run": "123:1",
        "lock_sha256": hashlib.sha256(b"").hexdigest(),
        "pytest_exit_before_gate": 0,
        "gate_errors": [],
        "requirements": {
            key: {"definition": rule, "criteria": criteria[key]}
            for key, rule in requirements.items()
            if not rule["retired"]
        },
    }
    phases = {"setup": "passed", "call": "passed", "teardown": "passed"}

    def test_report(scope, ident):
        return {
            **subject,
            "framework": scope,
            "tests": {
                "tests/test_example.py::test_example": {
                    "ids": [ident],
                    "method": "pytest",
                    "case": None,
                    "phases": phases,
                }
            },
        }

    (tmp_path / "root.json").write_text(json.dumps(test_report(None, "FIX-001")))
    output = tmp_path / "framework-evidence"
    report = test_report("demo", "FIX-002")
    if defect == "failed":
        report["tests"]["tests/test_example.py::test_example"]["phases"] = {
            **phases,
            "call": "failed",
        }
        report["pytest_exit_before_gate"] = 1
    elif defect == "commit":
        report["commit"] = "b" * 40
    elif defect == "attempt":
        report["run"] = "123:0"
    elif defect == "scope":
        report["framework"] = "other"
    elif defect == "lock":
        report["lock_sha256"] = "c" * 64

    def run(command, **kwargs):
        if command[0] == "git":
            return SimpleNamespace(
                returncode=0,
                stdout=str(
                    tmp_path
                    if "--show-toplevel" in command
                    else ""
                    if "status" in command
                    else commit
                ),
            )
        if "--verify-scenarios" in command and defect != "missing":
            payload = json.dumps(report)
            if defect == "duplicate":
                payload = '{"framework":"other",' + payload[1:]
            (output / "demo.json").write_text(payload)
        return SimpleNamespace(
            returncode=int("--verify-scenarios" in command and defect == "failed")
        )

    monkeypatch.setattr(framework_verification.subprocess, "run", run)
    result = framework_verification.verify_frameworks(tmp_path, output)
    assert result == int(defect is not None), (
        "invalid Framework evidence must fail the shared gate"
    )
    combined = output / "combined-traceability.json"
    assert combined.is_file(), "the shared gate must emit the combined result"
    observed = json.loads(combined.read_text())
    if defect is None:
        assert observed["counts"] == {"A": 3, "T": 3, "E": 2, "V": 2}
        assert observed["requirements"]["FIX-003"]["criteria"][0]["status"] == "NOT_RUN"
    elif defect == "failed":
        assert observed["counts"] == {"A": 3, "T": 3, "E": 2, "V": 1}
    else:
        assert observed["requirements"]["FIX-002"]["criteria"][0]["status"] == "NOT_RUN"
