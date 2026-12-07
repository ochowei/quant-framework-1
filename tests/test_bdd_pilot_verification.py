"""Prove that missing bindings and undefined steps cannot pass the pilot gate."""

import os
import subprocess
import sys
from pathlib import Path


def run_fixture(tmp_path, feature, test):
    source = Path(__file__).with_name("conftest.py")
    (tmp_path / "conftest.py").write_text(
        source.read_text(encoding="utf-8"), encoding="utf-8"
    )
    specs = tmp_path / "specs/repository"
    specs.mkdir(parents=True)
    (specs / "fixture.md").write_text(
        "# Fixture\n\nSpec category: Repository\n\n"
        "## Objective\n\nFixture.\n\n## Scope\n\nFixture.\n\n"
        "## Requirements\n\n### SNAP-014 — Fixture\n\nThe fixture MUST pass.\n\n"
        "## Acceptance Criteria\n\n- SNAP-014: Method: gherkin — Verify fixture.\n",
        encoding="utf-8",
    )
    folder = tmp_path / "features/repository"
    folder.mkdir(parents=True)
    (folder / "snapshot-immutability.feature").write_text(feature, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    requirement(*ids): formal Requirement references\n",
        encoding="utf-8",
    )
    (tmp_path / "test_fixture.py").write_text(test, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--strict-markers",
            "--verify-scenarios",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_pilot_rejects_uncollected_scenario(tmp_path):
    result = run_fixture(
        tmp_path,
        """@SNAP-014
Feature: Fixture
  Scenario: Collected
    Given a fixture
  Scenario: Uncollected
    Given a fixture
""",
        """from pytest_bdd import given, scenario
@scenario("features/repository/snapshot-immutability.feature", "Collected")
def test_collected():
    pass
@given("a fixture")
def fixture():
    pass
""",
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Scenarios not collected or not started: Uncollected" in result.stdout
    assert "1 passed" in result.stdout


def test_pilot_rejects_undefined_step(tmp_path):
    result = run_fixture(
        tmp_path,
        """@SNAP-014
Feature: Fixture
  Scenario: Undefined
    Given an undefined fixture
""",
        """from pytest_bdd import scenario
@scenario("features/repository/snapshot-immutability.feature", "Undefined")
def test_undefined():
    pass
""",
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Step definition is not found" in result.stdout
    assert "Scenarios without PASS: Undefined" in result.stdout
