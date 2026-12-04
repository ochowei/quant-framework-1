"""Smoke checks for the initial repository contract."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_core_asset_directories_exist():
    for name in ("frameworks", "datasets", "libs", "scripts"):
        assert (ROOT / name).is_dir(), name


def test_default_python_and_project():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    assert config["project"]["name"] == "quant-framework-1"
    assert config["project"]["requires-python"] == ">=3.12"


def test_shared_lib_is_importable():
    from libs import __doc__ as lib_doc

    assert lib_doc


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
