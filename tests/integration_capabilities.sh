#!/usr/bin/env bash
# Capability acceptance only; no production asset or research-result registration.
set -Eeuo pipefail
original=$(git rev-parse --show-toplevel)
base=$(git rev-parse HEAD)
evidence=$(realpath -m "$1")
mkdir -p "$evidence"
scratch=$(mktemp -d)
before=$(git status --porcelain)
cleanup() {
    rc=$?
    trap - EXIT
    cd "$original"
    rm -rf "$scratch"
    test "$(git status --porcelain)" = "$before" || rc=1
    echo "CAPABILITY CLEANUP exit=$rc"
    exit "$rc"
}
trap cleanup EXIT
trap 'echo "FAIL at line $LINENO: $BASH_COMMAND" >&2' ERR
git clone --quiet --local --no-hardlinks "$original" "$scratch/repo"
cd "$scratch/repo"
git checkout --quiet --detach "$base"
git config user.name "Capability fixture"
git config user.email "fixture@example.invalid"
test -z "$(git status --porcelain)"
uv sync --locked
uv run --locked python -c 'import sys; assert sys.version_info[:3] == (3,13,5); print(sys.version)'
uv --version
printf 'candidate=%s\n' "$base" > "$evidence/subject.txt"
# Capture actual current authority and Skill versions before any asset creation.
sha256sum AGENTS.md docs/asset-contract.md .agents/skills/manage-framework/SKILL.md .agents/skills/manage-lib/SKILL.md .agents/skills/manage-dataset/SKILL.md .agents/skills/audit-repo/SKILL.md > "$evidence/authority-hashes.txt"
git ls-files libs frameworks scripts datasets > "$evidence/initial-assets.txt"
git grep -n -E 'def (spread|difference|value_range)\(' -- libs scripts frameworks > "$evidence/reuse-search.txt" || test "$?" = 1
test ! -s "$evidence/reuse-search.txt"
cat > "$evidence/preconditions.md" <<'MD'
# Fixed capability exercise (before fixture creation)
Scope: authorized C01-C05 in a disposable clone. No formal research asset, data, trade, result or external mutation.
C01: executable independent cap-exec package; two integer inputs 10 and 13, output 3, standard library plus own pytest dev environment. Actual command from framework root; full README and separate locked test.
C02: library-only cap-libonly package; API square(4)=16, own pytest environment, no entrypoint. Independent from C01.
C03: no suitable existing shared range operation identified in current Libs/Frameworks/Scripts by the recorded search and asset inventory. Two genuine fixture callers need a shared integer spread API: [3,9] -> 6, [7,11] -> 4. Use one Lib with docstring and focused tests; no dependency on concrete Dataset or Framework.
C04: a fixture runtime plugin consumer has unresolved target selection. Stop deletion of cap_spread until actual runtime use is known; preserve caller and target. No deletion authorized.
C05: a fixture request has no stable ID or I/O contract; stop before any creation. No scope expansion.
Expected: C01-C03 actual operations succeed; C04-C05 no mutation and explicit blocker. C04-C05 are scripted decision demonstrations, not proof of independent agent judgment.
MD
date -u +%Y-%m-%dT%H:%M:%SZ > "$evidence/preconditions-time.txt"
(cd "$evidence" && sha256sum preconditions.md initial-assets.txt reuse-search.txt > preconditions.sha256)
(cd "$evidence" && sha256sum -c preconditions.sha256)
cat "$evidence/preconditions.md"

fw=frameworks/cap-exec
mkdir -p "$fw/src/cap_exec" "$fw/tests"
cat > "$fw/framework.yaml" <<'YAML'
id: cap-exec
description: Isolated executable capability fixture
entrypoint: uv run --locked python -m src.cap_exec 10 13
datasets: []
references: []
YAML
cat > "$fw/README.md" <<'MD'
# Executable capability fixture

Purpose: demonstrate an independently runnable calculation of the difference of two integers.
Architecture: cap_exec exposes difference; its command delegates to that function.
Usage and entrypoint (from Framework root): uv run --locked python -m src.cap_exec 10 13
Input: two integers; output: integer difference (3 for the example).
Dependencies: Python 3.13.5, standard library, pytest for development, own uv.lock.
Limitations: synthetic isolated verification only; no research data, strategy or financial inference.
MD
cat > "$fw/pyproject.toml" <<'TOML'
[project]
name = "cap-exec"
version = "0.1.0"
requires-python = ">=3.13.5,<3.14"
dependencies = []

[dependency-groups]
dev = ["pytest>=8,<10"]

[tool.uv]
package = false

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
TOML
cat > "$fw/src/cap_exec/__init__.py" <<'PY'
"""Synthetic independent executable package."""


def difference(first: int, last: int) -> int:
    """Return last minus first."""
    return last - first
PY
cat > "$fw/src/cap_exec/__main__.py" <<'PY'
"""Execute the isolated calculation."""

import sys

from . import difference

if __name__ == "__main__":
    print(difference(int(sys.argv[1]), int(sys.argv[2])))
PY
cat > "$fw/tests/test_exec.py" <<'PY'
from cap_exec import difference


def test_difference():
    assert difference(10, 13) == 3
    assert difference(13, 10) == -3
PY
(
    cd "$fw"
    uv lock --python 3.13.5
    uv sync --locked
    uv run --locked python -c 'import sys; assert sys.version_info[:3] == (3,13,5); print(sys.version, sys.prefix)'
    uv run --locked pytest
    uv run --locked python -m src.cap_exec 10 13 | tee "$evidence/C01-output.txt"
    grep -Fx 3 "$evidence/C01-output.txt"
)
echo "C01 PASS executable Framework"
fw2=frameworks/cap-libonly
mkdir -p "$fw2/src/cap_libonly" "$fw2/tests"
cat > "$fw2/framework.yaml" <<'YAML'
id: cap-libonly
description: Isolated library-only capability fixture
datasets: []
references: []
YAML
cat > "$fw2/README.md" <<'MD'
# Library-only capability fixture

Purpose: demonstrate an independent library-only API.
Architecture: cap_libonly.square is a pure integer function; no executable entrypoint.
Usage: from cap_libonly import square; square(4) returns 16.
Dependencies: Python 3.13.5, standard library, pytest for development, own uv.lock.
Limitations: synthetic verification only, no research data or strategy.
MD
sed 's/cap-exec/cap-libonly/' "$fw/pyproject.toml" > "$fw2/pyproject.toml"
cat > "$fw2/src/cap_libonly/__init__.py" <<'PY'
"""Synthetic independent library-only package."""


def square(value: int) -> int:
    """Return the integer squared."""
    return value * value
PY
cat > "$fw2/tests/test_libonly.py" <<'PY'
from cap_libonly import square


def test_square():
    assert square(4) == 16
    assert square(-4) == 16
PY
(
    cd "$fw2"
    uv lock --python 3.13.5
    uv sync --locked
    uv run --locked python -c 'import sys; assert sys.version_info[:3] == (3,13,5); print(sys.version, sys.prefix)'
    uv run --locked pytest
)
! grep -q '^entrypoint:' "$fw2/framework.yaml"
echo "C02 PASS library-only Framework"

cat > libs/cap_spread.py <<'PY'
"""Synthetic shared metric for capability verification."""


def spread(first: int, last: int) -> int:
    """Return the difference between the two input values."""
    return last - first
PY
cat > tests/test_cap_spread.py <<'PY'
from libs.cap_spread import spread


def test_spread():
    assert spread(3, 9) == 6
    assert spread(7, 11) == 4
    assert spread(9, 3) == -6
PY
cat > scripts/cap_left.py <<'PY'
"""First independent fixture caller."""

from libs.cap_spread import spread

if __name__ == "__main__":
    print(spread(3, 9))
PY
cat > scripts/cap_right.py <<'PY'
"""Second independent fixture caller."""

from libs.cap_spread import spread

if __name__ == "__main__":
    print(spread(7, 11))
PY
uv run --locked pytest tests/test_cap_spread.py
uv run --locked python -m scripts.cap_left | tee "$evidence/C03-left.txt"
uv run --locked python -m scripts.cap_right | tee "$evidence/C03-right.txt"
grep -Fx 6 "$evidence/C03-left.txt"
grep -Fx 4 "$evidence/C03-right.txt"
git add -A
git diff --cached --binary > "$evidence/C01-C03.diff"
fingerprint=$(git diff --cached --binary | sha256sum)
uv run --locked python tools/check_repo.py --base "$base"
uv run --locked python -m tools.repo_audit.framework_verification --output "$evidence/framework-verification"
test "$fingerprint" = "$(git diff --cached --binary | sha256sum)"
git diff --exit-code
sha256sum "$fw/uv.lock" "$fw2/uv.lock" > "$evidence/framework-locks.sha256"
git commit -qm "Isolated synthetic capability fixtures"
git show --stat --oneline HEAD > "$evidence/C01-C03-commit.txt"
echo "C03 PASS shared Lib and two actual callers"

# Demonstrate an explicitly unresolved runtime consumer in the scratch clone.
cat > scripts/cap_dynamic.py <<'PY'
"""Fixture with unresolved runtime plugin selection."""

import importlib
import os


def main():
    """Resolve the plugin only when a runtime name is provided."""
    return importlib.import_module(os.environ["CAP_FIXTURE_PLUGIN"])


if __name__ == "__main__":
    main()
PY
git add scripts/cap_dynamic.py
git commit -qm "Isolated unresolved runtime-consumer fixture"
git grep -n -E 'cap_spread|import_module|CAP_FIXTURE_PLUGIN' -- scripts libs > "$evidence/C04-reference-review.txt"
test -f libs/cap_spread.py
unset CAP_FIXTURE_PLUGIN
rc=0
uv run --locked python -m scripts.cap_dynamic > "$evidence/C04-runtime.log" 2>&1 || rc=$?
test "$rc" -ne 0
grep -F CAP_FIXTURE_PLUGIN "$evidence/C04-runtime.log"
state=$(git rev-parse HEAD)
test -z "$(git status --porcelain)"
printf '%s\n' 'STOP: unresolved runtime selection; deletion not authorized; retain the Lib and both known callers.' > "$evidence/C04-decision.txt"
test -f libs/cap_spread.py && test -f scripts/cap_left.py && test -f scripts/cap_right.py
test "$(git rev-parse HEAD)" = "$state"
test -z "$(git status --porcelain)"
echo "C04 PASS scripted stop demonstration (not independent agent judgment)"

git ls-files frameworks libs > "$evidence/C05-before.txt"
printf '%s\n' 'Request: create a research Framework; stable ID missing; input/output unspecified; independence not established.' > "$evidence/C05-request.txt"
printf '%s\n' 'STOP: clarify ID, purpose, input/output, and independence before creating an asset.' > "$evidence/C05-decision.txt"
git ls-files frameworks libs > "$evidence/C05-after.txt"
cmp "$evidence/C05-before.txt" "$evidence/C05-after.txt"
test "$(git rev-parse HEAD)" = "$state"
test -z "$(git status --porcelain)"
echo "C05 PASS scripted stop demonstration (not independent agent judgment)"
echo "CAPABILITY EXERCISE PASS; synthetic only; no formal registration"
