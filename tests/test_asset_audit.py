"""Regression tests for the repository audit's structural checks."""

import pytest
import yaml

from tools.check_repo import SKILLS, Audit


def write(root, path, content):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def dump(root, path, data):
    write(root, path, yaml.safe_dump(data, sort_keys=False))


@pytest.fixture
def repo(tmp_path):
    for name in ("frameworks", "datasets", "libs", "scripts"):
        (tmp_path / name).mkdir()
    for name in ("libs", "scripts"):
        dump(tmp_path, f"{name}/references.yaml", {})
    for name in SKILLS:
        write(
            tmp_path,
            f".agents/skills/{name}/SKILL.md",
            f"---\nname: {name}\ndescription: Test skill\n---\n\nInstructions.\n",
        )
    return tmp_path


def add_pair(root):
    fw = {
        "id": "fw",
        "description": "Test fixture only",
        "datasets": [{"id": "ds", "relation": "uses"}],
        "references": [],
    }
    ds = {
        "id": "ds",
        "version": "1.0",
        "description": "Test fixture only",
        "frequency": "1d",
        "timezone": "UTC",
        "format": "csv",
        "price_adjustment": "not_applicable",
        "availability": {"timestamp": "UTC day", "known_at": "unknown"},
        "schema": {"fields": {"date": "date", "value": "float"}},
        "sources": [{"id": "test", "provider": "fixture"}],
        "frameworks": [{"id": "fw", "relation": "used-by"}],
        "references": [],
    }
    dump(root, "frameworks/fw/framework.yaml", fw)
    dump(root, "datasets/ds/dataset.yaml", ds)
    for name in ("README.md", "pyproject.toml", "uv.lock"):
        write(root, f"frameworks/fw/{name}", "fixture")
    for name in ("src", "tests"):
        (root / "frameworks" / "fw" / name).mkdir()
    return fw, ds


def test_empty_repository_is_valid(repo):
    assert Audit(repo).run() == []


def test_linked_assets_are_valid(repo):
    add_pair(repo)
    assert Audit(repo).run() == []


def test_missing_reverse_link(repo):
    _, ds = add_pair(repo)
    ds["frameworks"] = []
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("missing Dataset reverse link" in e for e in Audit(repo).run())


def test_missing_forward_link(repo):
    fw, _ = add_pair(repo)
    fw["datasets"] = []
    dump(repo, "frameworks/fw/framework.yaml", fw)
    assert any("missing Framework forward link" in e for e in Audit(repo).run())


def test_dangling_external_reference(repo):
    dump(repo, "scripts/references.yaml", {"gone.py": [{"title": "x", "locator": "x"}]})
    assert any("unknown or invalid asset path" in e for e in Audit(repo).run())


def test_bad_script_and_duplicate_yaml(repo):
    write(repo, "scripts/broken.py", "def :")
    write(repo, "libs/references.yaml", "a: []\na: []\n")
    errors = Audit(repo).run()
    assert any("invalid Python source" in e for e in errors)
    assert any("duplicate mapping key" in e for e in errors)


def test_snapshot_manifest_without_storage(repo):
    add_pair(repo)
    path = "datasets/ds/snapshots/SNAP-001.yaml"
    snapshot = {
        "id": "SNAP-001",
        "dataset_version": "1.0",
        "source_id": "test",
        "acquired_at": "2025-01-01T00:00:00Z",
        "coverage": {"start": "2024-01-01", "end": "2024-12-31"},
        "sha256": "a" * 64,
        "validation": {"integrity": "unverified", "point_in_time": "unverified"},
    }
    dump(repo, path, snapshot)
    assert Audit(repo).run() == []
    snapshot["sha256"] = "bad"
    snapshot["source_id"] = "unknown"
    dump(repo, path, snapshot)
    errors = Audit(repo).run()
    assert any("sha256" in e for e in errors)
    assert any("source_id" in e for e in errors)


def test_reference_paths_and_skill_manifest(repo):
    write(repo, "libs/metrics.py", "def metric():\n    return 1\n")
    dump(
        repo,
        "libs/references.yaml",
        {"metrics.py": [{"title": "public", "locator": "x"}]},
    )
    assert Audit(repo).run() == []
    write(repo, ".agents/skills/manage-lib/SKILL.md", "missing header")
    assert any("invalid skill" in e for e in Audit(repo).run())


def test_implementation_plan_skill_manifest(repo):
    path = ".agents/skills/manage-implementation-plan/SKILL.md"
    assert Audit(repo).run() == []
    (repo / path).unlink()
    assert any("manage-implementation-plan/SKILL.md" in e for e in Audit(repo).run())
    write(repo, path, "missing header")
    assert any("manage-implementation-plan/SKILL.md" in e for e in Audit(repo).run())


@pytest.mark.parametrize("entrypoint", ["uv run python -m fw", "", 42, None])
def test_framework_entrypoint(repo, entrypoint):
    fw, _ = add_pair(repo)
    fw["entrypoint"] = entrypoint
    dump(repo, "frameworks/fw/framework.yaml", fw)
    errors = Audit(repo).run()
    if entrypoint == "uv run python -m fw":
        assert errors == []
    else:
        assert any("entrypoint" in error for error in errors)


@pytest.mark.parametrize("key", ["price_adjustment", "availability", "schema"])
def test_dataset_semantics_required(repo, key):
    _, ds = add_pair(repo)
    del ds[key]
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any(key in error for error in Audit(repo).run())


def test_dataset_availability_and_inline_schema(repo):
    _, ds = add_pair(repo)
    ds["availability"] = {"timestamp": "session date"}
    ds["schema"] = {"fields": {"date": ""}}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    errors = Audit(repo).run()
    assert any("availability.known_at" in error for error in errors)
    assert any("schema field names" in error for error in errors)


def test_external_schema_and_unstructured_dataset(repo):
    _, ds = add_pair(repo)
    ds["schema"] = {"path": "schema.yaml"}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    dump(repo, "datasets/ds/schema.yaml", {"fields": {"value": "float"}})
    assert Audit(repo).run() == []
    ds["schema"] = "not_applicable"
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert Audit(repo).run() == []


@pytest.mark.parametrize("value", ["../schema.yaml", "/tmp/schema.yaml", "absent.yaml"])
def test_invalid_schema_path(repo, value):
    _, ds = add_pair(repo)
    ds["schema"] = {"path": value}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("schema.path" in error for error in Audit(repo).run())


def test_invalid_external_schema(repo):
    _, ds = add_pair(repo)
    ds["schema"] = {"path": "schema.yaml"}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    dump(repo, "datasets/ds/schema.yaml", {"fields": {}})
    assert any("schema.fields" in error for error in Audit(repo).run())


def test_snapshot_integrity_fields_still_required(repo):
    add_pair(repo)
    path = "datasets/ds/snapshots/SNAP-002.yaml"
    dump(
        repo,
        path,
        {
            "id": "SNAP-002",
            "dataset_version": "1.0",
            "source_id": "test",
            "acquired_at": "2025-01-01T00:00:00Z",
            "coverage": {"start": "2024-01-01", "end": "2024-12-31"},
        },
    )
    errors = Audit(repo).run()
    assert any("sha256" in error for error in errors)
    assert any("validation" in error for error in errors)
