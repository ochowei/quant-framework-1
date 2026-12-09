"""Smoke checks for the initial repository contract."""

import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_core_asset_directories_exist():
    for name in ("frameworks", "datasets", "libs", "scripts"):
        assert (ROOT / name).is_dir(), name


@pytest.mark.requirement("DEP-001")
def test_default_python_and_project():
    assert sys.version_info[:3] == (3, 13, 5)
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.13.5"
    assert config["project"]["name"] == "quant-framework-1"
    assert config["project"]["requires-python"] == ">=3.13.5,<3.14"


def test_shared_lib_is_importable():
    from libs import __doc__ as lib_doc

    assert lib_doc


@pytest.mark.requirement("RESULT-001")
def test_reference_and_output_locations():
    for path in (
        "libs/references.yaml",
        "scripts/references.yaml",
        "outputs/index/README.md",
        "AGENTS.md",
    ):
        assert (ROOT / path).is_file(), path
    ignores = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "outputs/local/" in ignores
    assert "outputs/" not in ignores


@pytest.mark.requirement("RESULT-001")
def test_local_output_directory_is_git_ignored():
    import subprocess

    result = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "check-ignore",
            "outputs/local/fixture/run-1/result.json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "outputs/local/fixture/run-1/result.json"
