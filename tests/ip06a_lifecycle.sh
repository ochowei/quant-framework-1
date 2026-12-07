#!/usr/bin/env bash
# Agent-authored IP-06A acceptance procedure. No changes to the invoking repo.
set -Eeuo pipefail
base=${1:?full baseline commit required}
evidence=$(realpath -m "${2:?evidence directory required}")
original=$(git rev-parse --show-toplevel)
mkdir -p "$evidence"
scratch=$(mktemp -d)
cleanup() {
    rc=$?
    trap - EXIT
    cd "$original"
    rm -rf "$scratch"
    echo "CLEANUP exit=$rc"
    exit "$rc"
}
trap cleanup EXIT
trap 'echo "FAIL at line $LINENO: $BASH_COMMAND" >&2' ERR
git clone --quiet --local --no-hardlinks "$original" "$scratch/repo"
cd "$scratch/repo"
git checkout --quiet --detach "$base"
test "$(git rev-parse HEAD)" = "$base"
test -z "$(git status --porcelain)"
git config user.name "IP-06A synthetic acceptance"
git config user.email "acceptance@example.invalid"
git --version
uv --version
uv sync --locked
uv run --locked python -c 'import sys; assert sys.version_info[:2] == (3, 12); print(sys.version)'
cat AGENTS.md docs/asset-contract.md
for skill in manage-framework manage-dataset manage-lib manage-script audit-repo; do
    cat ".agents/skills/$skill/SKILL.md"
done
printf 'case\tskill\texpected\texit\tstatus\tbefore\tafter\n' > "$evidence/cases.tsv"
start() {
    case_id=$1
    skill=$2
    echo "CASE $case_id ($skill) precondition $(git rev-parse HEAD)"
    test -z "$(git status --porcelain)"
    git status --short
}
audit() {
    uv run --locked python tools/check_repo.py --base "$(git rev-parse HEAD)"
}
capture() {
    git diff --cached --binary > "$evidence/$case_id.diff"
    git diff --cached --stat
}
positive() {
    git add -A
    capture
    prior=$(git rev-parse HEAD)
    fingerprint=$(git diff --cached --binary | sha256sum)
    audit
    uv run --locked pytest
    uv run --locked ruff check .
    uv run --locked ruff format --check .
    test "$fingerprint" = "$(git diff --cached --binary | sha256sum)"
    git diff --exit-code
    git commit --quiet -m "Synthetic acceptance $case_id"
    printf '%s\t%s\tlegal operation\t0\tPASS\t%s\t%s\n' "$case_id" "$skill" "$prior" "$(git rev-parse HEAD)" >> "$evidence/cases.tsv"
    echo "CASE $case_id PASS"
}
negative() {
    expected=$1
    git add -A
    capture
    prior=$(git rev-parse HEAD)
    rc=0
    audit > "$evidence/$case_id.log" 2>&1 || rc=$?
    cat "$evidence/$case_id.log"
    test "$rc" -ne 0
    grep -F "$expected" "$evidence/$case_id.log"
    git reset --hard --quiet HEAD
    test -z "$(git status --porcelain)"
    printf '%s\t%s\t%s\t%s\tPASS\t%s\t%s\n' "$case_id" "$skill" "$expected" "$rc" "$prior" "$prior" >> "$evidence/cases.tsv"
    echo "CASE $case_id PASS (violation blocked)"
}
definition() {
    name=$1
    mkdir -p "datasets/$name/raw"
    cat > "datasets/$name/dataset.yaml" <<YAML
id: $name
version: '1.0'
description: Synthetic daily prices for isolated acceptance only
frequency: 1d
timezone: UTC
format: csv
price_adjustment: synthetic unadjusted prices
availability:
  timestamp: synthetic session date
  known_at: not_applicable
schema:
  fields:
    date: date
    close: integer
sources:
  - id: synthetic
    provider: agent-generated fixture
frameworks: []
references: []
YAML
    printf 'date,close\n2024-01-02,100\n2024-01-03,110\n2024-01-04,99\n' > "datasets/$name/raw/prices.csv"
}
snapshot() {
    name=$1
    version=$2
    file="datasets/ip06-history/raw/$name.csv"
    mkdir -p datasets/ip06-history/snapshots
    digest=$(sha256sum "$file" | cut -d ' ' -f 1)
    cat > "datasets/ip06-history/snapshots/$name.yaml" <<YAML
id: $name
dataset_version: '$version'
source_id: synthetic
acquired_at: "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
coverage:
  start: '2024-01-02'
  end: '2024-01-04'
sha256: $digest
validation:
  integrity: passed
  point_in_time: unverified
YAML
    test "$digest" = "$(sha256sum "$file" | cut -d ' ' -f 1)"
    echo "$name $digest"
    cp "$file" "$evidence/$name.csv"
}
link() {
    # Framework side authoritative; update both metadata files together.
    uv run --locked python - "$@" <<'PY'
import sys
from pathlib import Path
import yaml
fw, ds = sys.argv[1:]
fp = Path("frameworks") / fw / "framework.yaml"
dp = Path("datasets") / ds / "dataset.yaml"
f, d = [yaml.safe_load(p.read_text()) for p in (fp, dp)]
f["datasets"] = [{"id": ds, "relation": "uses"}]
d["frameworks"] = [{"id": fw, "relation": "used-by"}]
for p, obj in ((fp, f), (dp, d)):
    p.write_text(yaml.safe_dump(obj, sort_keys=False))
PY
}
framework_run() {
    (
        cd "frameworks/$1"
        uv sync --locked
        uv run --locked pytest
        uv run --locked python -m ip06_package | tee "$evidence/$case_id.entrypoint"
        grep -Fx "$2" "$evidence/$case_id.entrypoint"
    )
}
reference() {
    uv run --locked python - "$@" <<'PY'
import sys
from pathlib import Path
import yaml
kind, action, old, *rest = sys.argv[1:]
p = Path(kind) / "references.yaml"
d = yaml.safe_load(p.read_text()) or {}
if action == "add":
    title, url = rest
    d[old] = [{"title": title, "locator": url, "type": "documentation"}]
elif action == "rename":
    d[rest[0]] = d.pop(old)
else:
    del d[old]
p.write_text(yaml.safe_dump(d, sort_keys=False))
PY
}
# D01: acquired synthetic bytes and their actual hash; a separate snapshot-free
# current definition permits legal rename/delete without a removal exception.
start D01 manage-dataset
definition ip06-history
definition ip06-current
mv datasets/ip06-history/raw/prices.csv datasets/ip06-history/raw/S1.csv
snapshot S1 1.0
positive
start D02 manage-dataset
sed -i "s/version: '1.0'/version: '1.1'/" datasets/ip06-history/dataset.yaml
printf 'date,close\n2024-01-02,100\n2024-01-03,110\n2024-01-04,100\n' > datasets/ip06-history/raw/S2.csv
snapshot S2 1.1
cmp datasets/ip06-history/raw/S1.csv "$evidence/S1.csv"
positive
# F01: independent installable package, real generated lock, own pytest.
start F01 manage-framework
fw=frameworks/ip06-fw
mkdir -p "$fw/src/ip06_package" "$fw/tests"
cat > "$fw/framework.yaml" <<'YAML'
id: ip06-fw
description: Synthetic independent package
entrypoint: uv run --locked python -m ip06_package
datasets: []
references: []
YAML
cat > "$fw/README.md" <<'MD'
# Synthetic acceptance framework

Run from this directory: `uv run --locked python -m ip06_package`.
This package is a synthetic test, not a research engine.
MD
cat > "$fw/pyproject.toml" <<'TOML'
[project]
name = "ip06-package"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = []

[build-system]
requires = ["hatchling==1.27.0"]
build-backend = "hatchling.build"

[dependency-groups]
dev = ["pytest>=8,<10"]

[tool.hatch.build.targets.wheel]
packages = ["src/ip06_package"]
TOML
cat > "$fw/src/ip06_package/__init__.py" <<'PY'
"""Independent synthetic package."""


def value() -> int:
    return 99
PY
cat > "$fw/src/ip06_package/__main__.py" <<'PY'
from ip06_package import value

print(value())
PY
cat > "$fw/tests/test_value.py" <<'PY'
from ip06_package import value


def test_value():
    assert value() == 99
PY
link ip06-fw ip06-current
(cd "$fw" && uv lock)
framework_run ip06-fw 99
positive
start F02 manage-framework
sed -i 's/99/100/' "$fw/src/ip06_package/__init__.py" "$fw/tests/test_value.py"
framework_run ip06-fw 100
positive
start F03 manage-framework
git mv "$fw" frameworks/ip06-fw-renamed
# Move ignored environment separately by rebuilding from the real lock.
rm -rf "$fw"
fw=frameworks/ip06-fw-renamed
rm -rf "$fw/.venv"
sed -i 's/id: ip06-fw$/id: ip06-fw-renamed/' "$fw/framework.yaml"
link ip06-fw-renamed ip06-current
framework_run ip06-fw-renamed 100
positive
# L01: reusable API, focused tests and reference index.
start L01 manage-lib
cat > libs/ip06_metrics.py <<'PY'
"""Synthetic return and drawdown calculations."""


def total_return(first: int, last: int) -> float:
    return (last - first) / first


def drawdown(prices: list[int]) -> float:
    peak = prices[0]
    worst = 0.0
    for price in prices:
        peak = max(peak, price)
        worst = min(worst, (price - peak) / peak)
    return worst
PY
cat > tests/test_ip06_metrics.py <<'PY'
from libs.ip06_metrics import drawdown, total_return


def test_metrics():
    assert total_return(100, 99) == -0.01
    assert drawdown([100, 110, 99]) == -0.1
PY
reference libs add ip06_metrics.py 'Python max built-in' 'https://docs.python.org/3/library/functions.html#max'
positive
start L02 manage-lib
cat >> libs/ip06_metrics.py <<'PY'


def final_value(prices: list[int]) -> int:
    return prices[-1]
PY
cat >> tests/test_ip06_metrics.py <<'PY'


def test_final_value():
    from libs.ip06_metrics import final_value

    assert final_value([100, 110, 99]) == 99
PY
positive
# S01: root Script using the Lib and Dataset, plus independently locked PEP723.
start S01 manage-script
cat > scripts/ip06_run.py <<'PY'
"""Execute the synthetic calculation from the repository root."""

import argparse
import csv
import json
from pathlib import Path

from libs.ip06_metrics import drawdown, total_return

DATASET = "ip06-current"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=f"datasets/{DATASET}/raw/prices.csv")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with Path(args.input).open() as handle:
        prices = [int(row["close"]) for row in csv.DictReader(handle)]
    result = {
        "total_return": total_return(prices[0], prices[-1]),
        "mdd": drawdown(prices),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, sort_keys=True) + "\\n")
    print(result)


if __name__ == "__main__":
    main()
PY
# Replace escaped newline in generated Python source with ordinary escape.
sed -i 's/\\\\n/\\n/' scripts/ip06_run.py
cat > scripts/ip06_isolated.py <<'PY'
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
print(99)
PY
uv lock --script scripts/ip06_isolated.py
reference scripts add ip06_run.py 'Python csv documentation' 'https://docs.python.org/3/library/csv.html'
reference scripts add ip06_isolated.py 'Python print built-in' 'https://docs.python.org/3/library/functions.html#print'
run_script() {
    output="outputs/local/$1/$case_id/result.json"
    uv run --locked python -m "scripts.$1" --output "$output"
    uv run --locked python - "$output" <<'PY'
import json
import sys
from pathlib import Path
d = json.loads(Path(sys.argv[1]).read_text())
assert d["total_return"] == -0.01
assert d["mdd"] == -0.1
PY
    cp "$output" "$evidence/$case_id-result.json"
}
run_script ip06_run
uv run --locked --script scripts/ip06_isolated.py | grep -Fx 99
positive
start S02 manage-script
sed -i 's/print(99)/print(100)/' scripts/ip06_isolated.py
uv lock --script scripts/ip06_isolated.py
sed -i '/"mdd": drawdown(prices),/a\        "observations": len(prices),' scripts/ip06_run.py
run_script ip06_run
uv run --locked --script scripts/ip06_isolated.py | grep -Fx 100
positive
# D03: rename current snapshot-free definition, update both relationship sides
# and Script's actual input path; historical dataset/manifests stay untouched.
start D03 manage-dataset
git mv datasets/ip06-current datasets/ip06-current-renamed
mkdir -p datasets/ip06-current-renamed/raw
if test -f datasets/ip06-current/raw/prices.csv; then
    mv datasets/ip06-current/raw/prices.csv datasets/ip06-current-renamed/raw/
    rmdir datasets/ip06-current/raw datasets/ip06-current
fi
sed -i 's/id: ip06-current$/id: ip06-current-renamed/' datasets/ip06-current-renamed/dataset.yaml
link ip06-fw-renamed ip06-current-renamed
sed -i 's/ip06-current"/ip06-current-renamed"/' scripts/ip06_run.py
run_script ip06_run
framework_run ip06-fw-renamed 100
positive
# L03: rename and update caller and reference key, preserve prior commit.
start L03 manage-lib
git mv libs/ip06_metrics.py libs/ip06_metrics_renamed.py
sed -i 's/libs.ip06_metrics import/libs.ip06_metrics_renamed import/g' scripts/ip06_run.py tests/test_ip06_metrics.py
reference libs rename ip06_metrics.py ip06_metrics_renamed.py
run_script ip06_run
positive
# S03: rename root Script and independently locked PEP723 pair.
start S03 manage-script
git mv scripts/ip06_run.py scripts/ip06_run_renamed.py
git mv scripts/ip06_isolated.py scripts/ip06_isolated_renamed.py
git mv scripts/ip06_isolated.py.lock scripts/ip06_isolated_renamed.py.lock
reference scripts rename ip06_run.py ip06_run_renamed.py
reference scripts rename ip06_isolated.py ip06_isolated_renamed.py
run_script ip06_run_renamed
uv run --locked --script scripts/ip06_isolated_renamed.py | grep -Fx 100
positive
# Synthetic historical index: actual pinned code/data run; never published to main.
start H01 audit-repo
pinned=$(git rev-parse HEAD)
history_output=outputs/local/ip06_run_renamed/H01/result.json
uv run --locked python -m scripts.ip06_run_renamed --input datasets/ip06-history/raw/S1.csv --output "$history_output"
digest=$(sha256sum "$history_output" | cut -d ' ' -f 1)
cp "$history_output" "$evidence/H01-result.json"
cat > outputs/index/ip06-synthetic.yaml <<YAML
asset: scripts/ip06_run_renamed.py
git_commit: $pinned
execution_id: ip06-synthetic
datasets:
  - id: ip06-history
    snapshot: S1
command: uv run --locked python -m scripts.ip06_run_renamed --input datasets/ip06-history/raw/S1.csv --output $history_output
sha256: $digest
YAML
positive
# All negative candidates are restored after the expected, specific rejection.
start N01 manage-framework
git rm "$fw/README.md"
negative 'required regular file is missing'
start N02 manage-dataset
sed -i 's/source_id: synthetic/source_id: unknown/' datasets/ip06-history/snapshots/S1.yaml
negative 'source_id is not registered'
start N03 manage-lib
printf '\nfrom scripts.ip06_run_renamed import main\n' >> libs/ip06_metrics_renamed.py
negative 'forbidden Lib dependency'
start N04 manage-script
cp scripts/ip06_isolated_renamed.py.lock scripts/orphan.py.lock
negative 'orphan script lock'
start N05 manage-framework
sed -i '/frameworks:/,$d' datasets/ip06-current-renamed/dataset.yaml
printf 'frameworks: []\nreferences: []\n' >> datasets/ip06-current-renamed/dataset.yaml
negative 'missing Dataset reverse link'
start N06 manage-lib
reference libs add nonexistent.py 'Python documentation' 'https://docs.python.org/3/'
negative 'unknown or invalid asset path'
start N07 manage-dataset
sed -i "s/^sha256:.*/sha256: '$(printf '%064d' 0)'/" datasets/ip06-history/snapshots/S1.yaml
negative 'Snapshot identity/content/lineage is immutable'
start N08 audit-repo
git rm outputs/index/ip06-synthetic.yaml
negative 'formal result index removal is forbidden'
start N09 audit-repo
cp outputs/index/ip06-synthetic.yaml outputs/index/ip06-invalid.yaml
sed -i "s/^git_commit:.*/git_commit: '$(printf '%040d' 1)'/; s/execution_id: ip06-synthetic/execution_id: ip06-invalid/" outputs/index/ip06-invalid.yaml
negative 'historical commit unavailable or not reachable'
start N10 manage-dataset
sed -i 's/^sha256:.*/sha256: bad/' datasets/ip06-history/snapshots/S2.yaml
negative 'sha256 must be 64 hex digits'
start N11 manage-lib
printf 'from libs.ip06_metrics_renamed import drawdown\n' > libs/ip06_cycle.py
printf '\nfrom libs.ip06_cycle import drawdown\n' >> libs/ip06_metrics_renamed.py
negative 'Lib dependency cycle'
start N12 manage-dataset
# Skill stop: review pinned index before an attempted deletion; then test
# adversarial staged removal separately, without invoking an exception.
git grep -n 'ip06-history' -- outputs/index
git grep -n 'snapshot: S1' -- outputs/index
echo "Skill refuses referenced Snapshot deletion"
git rm datasets/ip06-history/snapshots/S1.yaml
negative 'referenced Snapshot removal is forbidden'
# F04: review dependencies, unlink Dataset, remove only requested Framework.
start F04 manage-framework
git grep -n 'ip06-fw-renamed' -- datasets frameworks scripts libs outputs/index
sed -i '/frameworks:/,$d' datasets/ip06-current-renamed/dataset.yaml
printf 'frameworks: []\nreferences: []\n' >> datasets/ip06-current-renamed/dataset.yaml
git rm -r "$fw"
rm -rf "$fw"
test -z "$(git grep -l 'ip06-fw-renamed' -- datasets scripts libs outputs/index || true)"
positive
# S04: delete current script pair; historical index and pinned run stay valid.
start S04 manage-script
git grep -n 'scripts/ip06_run_renamed.py' -- outputs/index
git show "$pinned:scripts/ip06_run_renamed.py" > "$evidence/historical-script.py"
git rm scripts/ip06_run_renamed.py scripts/ip06_isolated_renamed.py scripts/ip06_isolated_renamed.py.lock
reference scripts delete ip06_run_renamed.py
reference scripts delete ip06_isolated_renamed.py
positive
# L04: after removing caller, inspect remaining active users and remove test.
start L04 manage-lib
git grep -n 'ip06_metrics_renamed' -- libs scripts frameworks tests outputs/index
git rm tests/test_ip06_metrics.py libs/ip06_metrics_renamed.py
reference libs delete ip06_metrics_renamed.py
test -z "$(git grep -l 'ip06_metrics_renamed' -- libs scripts frameworks tests || true)"
positive
# D04: delete only the unused snapshot-free definition; preserve S1/S2.
start D04 manage-dataset
git grep -n 'ip06-current-renamed' -- datasets frameworks scripts libs outputs/index
test ! -d datasets/ip06-current-renamed/snapshots
test -z "$(git grep -l 'ip06-current-renamed' -- frameworks scripts libs outputs/index || true)"
git rm datasets/ip06-current-renamed/dataset.yaml
rm -rf datasets/ip06-current-renamed
positive
# Explicit read-only audit of a clean candidate and historical evidence.
start A06 audit-repo
before=$(git status --porcelain=v1)
uv run --locked python tools/check_repo.py
audit
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
test "$before" = "$(git status --porcelain=v1)"
test -z "$(git diff HEAD --binary)"
test "$(sha256sum "$history_output" | cut -d ' ' -f 1)" = "$digest"
cmp datasets/ip06-history/raw/S1.csv "$evidence/S1.csv"
cmp datasets/ip06-history/raw/S2.csv "$evidence/S2.csv"
git log --oneline "$base"..HEAD > "$evidence/isolated-commits.txt"
git diff "$base"..HEAD --stat
printf 'A06\taudit-repo\tread-only audit and retained evidence\t0\tPASS\t%s\t%s\n' "$(git rev-parse HEAD)" "$(git rev-parse HEAD)" >> "$evidence/cases.tsv"
cat "$evidence/cases.tsv"
test "$(grep -Ec '^[FDLS]0[1-4]' "$evidence/cases.tsv")" = 16
test "$(grep -Ec '^N[0-9][0-9]' "$evidence/cases.tsv")" = 12
echo "IP06A_ACCEPTANCE_PASS: 16 lifecycle operations, 12 rejected candidates, historical evidence and read-only audit"
