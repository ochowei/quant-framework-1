"""Exercise pre-PR CI routing and the real base-selection shell command."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow():
    return yaml.load(
        (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


def test_preflight_trigger():
    config = workflow()
    assert "pull_request" in config["on"]
    assert set(config["on"]["push"]["branches"]) == {"main", "preflight/**"}


@pytest.mark.parametrize("mode", ["regular", "preflight", "stale"])
def test_preflight_base_selection(tmp_path, mode):
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=tmp_path, text=True
        ).strip()

    git("init", "-q")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--allow-empty",
        "-qm",
        "base",
    )
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", base)
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--allow-empty",
        "-qm",
        "candidate",
    )
    candidate = git("rev-parse", "HEAD")
    if mode == "stale":
        git("update-ref", "refs/remotes/origin/main", candidate)
        git("reset", "--hard", base)
    step = next(
        item
        for item in workflow()["jobs"]["checks"]["steps"]
        if item.get("name") == "Repository audit"
    )
    # Stub only uv to record the selected base; actual locked checks run in CI.
    result = subprocess.run(
        [
            "bash",
            "-euo",
            "pipefail",
            "-c",
            'uv() { printf "UV:%s\\n" "$*"; };\n' + step["run"],
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "BASE_SHA": candidate,
            "PREFLIGHT": str(mode != "regular").lower(),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    if mode == "stale":
        assert result.returncode != 0
        assert "UV:" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        expected = base if mode == "preflight" else candidate
        assert (
            f"UV:run --locked python tools/check_repo.py --base {expected}"
            in result.stdout
        )
