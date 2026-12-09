#!/usr/bin/env bash
# Isolated synthetic operation acceptance, not research data or a formal result.
set -Eeuo pipefail
original=$(git rev-parse --show-toplevel)
base=$(git rev-parse HEAD)
evidence=$(realpath -m "${1:?new evidence directory required}")
mkdir -p "$evidence"
scratch=$(mktemp -d)
before=$(git status --porcelain)
cleanup() {
    rc=$?
    trap - EXIT
    cd "$original"
    rm -rf "$scratch"
    test "$(git status --porcelain)" = "$before" || rc=1
    echo "E3B CLEANUP exit=$rc"
    exit "$rc"
}
trap cleanup EXIT
git clone --quiet --local --no-hardlinks "$original" "$scratch/repo"
cd "$scratch/repo"
git checkout --quiet --detach "$base"
uv sync --locked
test "$(git rev-parse HEAD)" = "$base"

# manage-dataset: acquire actual synthetic bytes, register a definition and hash.
ds=datasets/e3-fixture
mkdir -p "$ds/raw" "$ds/snapshots"
printf 'date,value\n2024-01-02,100\n2024-01-03,110\n' > "$ds/raw/values.csv"
digest=$(sha256sum "$ds/raw/values.csv" | cut -d ' ' -f 1)
cat > "$ds/dataset.yaml" <<'YAML'
id: e3-fixture
version: '1.0'
description: Synthetic operation exercise only
frequency: 1d
timezone: UTC
format: csv
sources:
  - id: synthetic
    provider: test fixture
frameworks: []
references: []
price_adjustment: not_applicable
availability:
  timestamp: synthetic observation
  known_at: not_applicable
schema:
  fields:
    date: date
    value: integer
YAML
cat > "$ds/snapshots/S1.yaml" <<YAML
id: S1
dataset_version: '1.0'
source_id: synthetic
acquired_at: "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
coverage:
  start: '2024-01-02'
  end: '2024-01-03'
sha256: $digest
validation:
  integrity: passed
  point_in_time: unverified
YAML
test "$digest" = "$(sha256sum "$ds/raw/values.csv" | cut -d ' ' -f 1)"
echo "DATASET synthetic bytes SHA-256 $digest"

# manage-lib and manage-script: small executable capability, focused direct test.
cat > libs/e3_fixture_metric.py <<'PY'
"""Synthetic metric for operational verification."""


def difference(first: int, last: int) -> int:
    """Return the arithmetic difference."""
    return last - first
PY
cat > tests/test_e3_fixture_metric.py <<'PY'
from libs.e3_fixture_metric import difference


def test_difference():
    assert difference(100, 110) == 10
PY
cat > scripts/e3_fixture_run.py <<'PY'
"""Run a synthetic operation from the repository root."""

import csv
from pathlib import Path

from libs.e3_fixture_metric import difference


def main():
    with Path("datasets/e3-fixture/raw/values.csv").open() as source:
        values = [int(row["value"]) for row in csv.DictReader(source)]
    print(difference(values[0], values[-1]))


if __name__ == "__main__":
    main()
PY
test "$(uv run --locked python -m scripts.e3_fixture_run)" = 10
echo "LIB/SCRIPT actual output 10"

# manage-framework + manage-spec: two separate environments, each with a
# locally defined public behavior; one has pytest only, one uses pytest-bdd.
for name in e3-plain e3-bdd; do
    fw="frameworks/$name"
    mkdir -p "$fw/src/e3_package" "$fw/tests" "$fw/specs"
    cat > "$fw/framework.yaml" <<YAML
id: $name
description: Synthetic independent Framework for acceptance only
entrypoint: uv run --locked python src/e3_package/__main__.py
datasets: []
references: []
YAML
    cat > "$fw/README.md" <<'MD'
# Synthetic Framework

This fixture verifies the independent environment only.
Run from this directory: `uv run --locked python src/e3_package/__main__.py`.
MD
    cat > "$fw/src/e3_package/__init__.py" <<'PY'
"""Synthetic independent Framework package."""
PY
    printf 'print(42)\n' > "$fw/src/e3_package/__main__.py"
    if [[ "$name" == e3-plain ]]; then
        deps='"pytest==9.2.0"'
        ident=OPFIX-001
        method=pytest
        cat > "$fw/tests/test_fixture.py" <<'PY'
import importlib.util

import pytest


@pytest.mark.requirement("OPFIX-001")
def test_independent_plain():
    assert importlib.util.find_spec("pytest_bdd") is None
    assert importlib.util.find_spec("yaml") is None
    assert 6 * 7 == 42
PY
    else
        deps='"pytest==9.2.0", "pytest-bdd==9.0.1"'
        ident=OPFIX-002
        method=gherkin
        mkdir -p "$fw/features"
        cat > "$fw/features/local.feature" <<'GHERKIN'
@OPFIX-002
Feature: Isolated behavior
  Scenario Outline: Compute fixture value
    Given the multiplier <multiplier>
    Then the result is <result>
    Examples:
      | multiplier | result |
      | 6          | 42     |
      | 7          | 49     |
GHERKIN
        cat > "$fw/tests/test_fixture.py" <<'PY'
from pytest_bdd import given, parsers, scenario, then


@scenario("../features/local.feature", "Compute fixture value")
def test_compute():
    pass


@given(parsers.parse("the multiplier {multiplier:d}"), target_fixture="value")
def multiplier_value(multiplier):
    return multiplier


@then(parsers.parse("the result is {result:d}"))
def result_value(value, result):
    assert value * 7 == result
PY
    fi
    cat > "$fw/specs/fixture.md" <<MD
# Synthetic independent behavior

Spec category: Asset

## Objective

Verify an isolated environment.

## Scope

Synthetic fixture only.

## Requirements

### $ident — Fixture behavior

The fixture MUST execute the specified behavior.

## Acceptance Criteria

- $ident: Method: $method — Verify the fixture behavior.
MD
    cat > "$fw/pyproject.toml" <<TOML
[project]
name = "$name"
version = "0.1.0"
requires-python = ">=3.13.5,<3.14"
dependencies = []

[dependency-groups]
dev = [$deps]

[tool.uv]
package = false

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
TOML
    (cd "$fw" && uv lock --python 3.13.5 && uv sync --locked && uv run --locked python -c 'import sys; assert sys.version_info[:3] == (3,13,5)' && test "$(uv run --locked python src/e3_package/__main__.py)" = 42)
    sha256sum "$fw/uv.lock"
done

git add -A
# audit-repo: selected candidate, actual root checks, immutable staged diff.
fingerprint=$(git diff --cached --binary | sha256sum)
uv run --locked python tools/check_repo.py --base "$base"
uv run --locked pytest --strict-markers --verify-scenarios --traceability-report="$evidence/root.json"
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -m tools.repo_audit.framework_verification --output "$evidence/positive"
test "$fingerprint" = "$(git diff --cached --binary | sha256sum)"
git diff --exit-code
uv run --locked python - "$evidence/positive" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

folder = Path(sys.argv[1])
summary = json.loads((folder / "framework-summary.json").read_text())
registered = {
    path.parts[1]
    for name in subprocess.check_output(
        ["git", "ls-files", "-z", "frameworks/*/framework.yaml"], text=True
    ).split("\0")
    if len((path := Path(name)).parts) == 3
}
assert {"e3-plain", "e3-bdd"} <= registered
assert summary["status"] == "PASS"
assert sorted(row["framework"] for row in summary["frameworks"]) == sorted(registered)
assert all(row["status"] == "PASS" for row in summary["frameworks"])
plain = json.loads((folder / "e3-plain.json").read_text())
bdd = json.loads((folder / "e3-bdd.json").read_text())
assert plain["requirements"]["OPFIX-001"]["criteria"][0]["status"] == "PASS"
assert bdd["requirements"]["OPFIX-002"]["criteria"][0]["status"] == "PASS"
assert bdd["scenario_counts"] == {"expected": 2, "passed": 2}
print("POSITIVE all registered independent Frameworks PASS; plain and BDD fixtures verified")
PY

# manage-spec negative: a real duplicate identity is rejected, not committed.
cp frameworks/e3-plain/specs/fixture.md frameworks/e3-bdd/specs/duplicate.md
git add frameworks/e3-bdd/specs/duplicate.md
rc=0
uv run --locked python tools/check_repo.py --base "$base" > "$evidence/duplicate.log" 2>&1 || rc=$?
test "$rc" -ne 0
grep -F 'duplicate Requirement ID OPFIX-001' "$evidence/duplicate.log"
git rm --cached -q frameworks/e3-bdd/specs/duplicate.md
rm frameworks/e3-bdd/specs/duplicate.md
test "$fingerprint" = "$(git diff --cached --binary | sha256sum)"

# Framework gate negative: an applicable local Scenario lacks a binding.
cat >> frameworks/e3-bdd/features/local.feature <<'GHERKIN'

  Scenario: Missing binding
    Given the multiplier 6
    Then the result is 42
GHERKIN
git add frameworks/e3-bdd/features/local.feature
rc=0
uv run --locked python -m tools.repo_audit.framework_verification --output "$evidence/negative" > "$evidence/missing-scenario.log" 2>&1 || rc=$?
test "$rc" -ne 0
grep -F 'Scenarios without PASS: Missing binding' "$evidence/missing-scenario.log"
uv run --locked python - "$evidence/negative" <<'PY'
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
summary = json.loads((folder / "framework-summary.json").read_text())
assert summary["status"] == "FAIL"
bdd = json.loads((folder / "e3-bdd.json").read_text())
assert bdd["scenario_counts"] == {"expected": 3, "passed": 2}
assert "Missing binding" in bdd["missing_scenarios"]
print("NEGATIVE unbound local Scenario rejected")
PY
echo "E3B OPERATIONS PASS (synthetic only; no formal experiment)"
