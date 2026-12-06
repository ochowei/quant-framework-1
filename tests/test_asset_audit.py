"""Regression tests for the repository audit's structural checks."""

import subprocess

import pytest
import yaml

from tools.check_repo import ROOT_DIRS, ROOT_FILES, SKILLS, Audit


def write(root, path, content):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def dump(root, path, data):
    write(root, path, yaml.safe_dump(data, sort_keys=False))


@pytest.fixture
def repo(tmp_path):
    for name in ROOT_DIRS:
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    for name in ROOT_FILES:
        write(tmp_path, name, "fixture")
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
    write(root, "frameworks/fw/README.md", "fixture")
    write(root, "frameworks/fw/pyproject.toml", '[project]\nname = "fw"\n')
    write(root, "frameworks/fw/uv.lock", "version = 1\n")
    write(root, "frameworks/fw/src/fw/__init__.py", "")
    write(root, "frameworks/fw/tests/test_fw.py", "def test_fw():\n    pass\n")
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


def test_root_layout_and_ignored_paths(repo):
    write(repo, "outputs/local/result.txt", "local output")
    write(repo, ".venv/ignore.txt", "local environment")
    assert Audit(repo).run() == []
    write(repo, "unapproved.txt", "unexpected")
    assert any("unexpected repository root entry" in e for e in Audit(repo).run())
    (repo / "AGENTS.md").unlink()
    assert any("AGENTS.md" in e for e in Audit(repo).run())


def test_symlink_ancestor_is_rejected(repo, tmp_path):
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("test", encoding="utf-8")
    (repo / "scripts" / "escape.py").symlink_to(outside)
    assert any("symlink" in e for e in Audit(repo).run())


def test_framework_structure(repo):
    add_pair(repo)
    assert Audit(repo).run() == []
    (repo / "frameworks/fw/src/fw/__init__.py").unlink()
    (repo / "frameworks/fw/tests/test_fw.py").unlink()
    write(repo, "frameworks/fw/pyproject.toml", "not toml")
    errors = Audit(repo).run()
    assert any("Python package" in e for e in errors)
    assert any("Python test file" in e for e in errors)
    assert any("project TOML" in e for e in errors)


@pytest.mark.parametrize(
    ("start", "end", "valid"),
    [
        ("2024-01-01", "2024-01-02", True),
        ("2024-01-02", "2024-01-01", False),
        ("2024-01-01", "2024-01-02T00:00:00Z", False),
        ("2024-01-01T00:00:00", "2024-01-02T00:00:00", False),
        ("2024-01-01T01:00:00+02:00", "2024-01-01T00:00:00Z", True),
    ],
)
def test_coverage_order(repo, start, end, valid):
    add_pair(repo)
    dump(
        repo,
        "datasets/ds/snapshots/SNAP.yaml",
        {
            "id": "SNAP",
            "dataset_version": "1.0",
            "source_id": "test",
            "acquired_at": "2025-01-01T00:00:00Z",
            "coverage": {"start": start, "end": end},
            "sha256": "a" * 64,
            "validation": {"integrity": "unverified", "point_in_time": "unverified"},
        },
    )
    errors = Audit(repo).run()
    assert (not errors) == valid


def test_script_lock_pair(repo):
    write(repo, "scripts/plain.py", "print(1)\n")
    assert Audit(repo).run() == []
    write(
        repo,
        "scripts/isolated.py",
        '# /// script\n# requires-python = ">=3.12"\n# dependencies = []\n# ///\n',
    )
    write(repo, "scripts/isolated.py.lock", "version = 1\n")
    assert Audit(repo).run() == []
    write(repo, "scripts/plain.py.lock", "version = 1\n")
    write(repo, "scripts/orphan.py.lock", "version = 1\n")
    errors = Audit(repo).run()
    assert any("lock requires PEP 723" in e for e in errors)
    assert any("orphan script lock" in e for e in errors)
    (repo / "scripts/isolated.py.lock").unlink()
    assert any("requires corresponding lock" in e for e in Audit(repo).run())


def test_security_errors_redacted_and_review_separate(repo):
    token = "gh" + "p_" + "A" * 36
    write(repo, ".env.example", "TOKEN=example\n")
    write(repo, "README.md", "https://example.org/public\n")
    assert Audit(repo).run() == []
    write(repo, "README.md", "https://" + "drive.google.com/file/d/example\n")
    audit = Audit(repo)
    assert audit.run() == []
    assert any("possible private link" in e for e in audit.reviews)
    write(repo, "README.md", token)
    write(repo, ".env", "example")
    errors = Audit(repo).run()
    assert any("GitHub credential" in e for e in errors)
    assert any("prohibited sensitive filename" in e for e in errors)
    assert all(token not in e for e in errors)


def test_git_index_paths_and_untracked_files(repo):
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    write(repo, ".gitignore", "outputs/local/\n.venv/\n")
    write(repo, "libs/example.py", "VALUE = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    write(repo, "untracked.txt", "not a candidate")
    write(repo, "outputs/local/result.txt", "ignored output")
    write(repo, "scripts/.untracked", "not a candidate")
    assert Audit(repo).run() == []
    subprocess.run(["git", "-C", str(repo), "add", "scripts/.untracked"], check=True)
    assert any("unexpected entry in scripts" in e for e in Audit(repo).run())
    subprocess.run(["git", "-C", str(repo), "add", "untracked.txt"], check=True)
    assert any("unexpected repository root entry" in e for e in Audit(repo).run())


def test_invalid_pep723_metadata_and_lock(repo):
    write(repo, "scripts/isolated.py", "# /// script\n# invalid\n# ///\n")
    write(repo, "scripts/isolated.py.lock", "version = 1\n")
    assert any("invalid PEP 723 metadata" in e for e in Audit(repo).run())
    write(repo, "scripts/isolated.py", "# /// script\n# dependencies = []\n# ///\n")
    write(repo, "scripts/isolated.py.lock", "invalid")
    assert any("invalid script lock TOML" in e for e in Audit(repo).run())


def test_private_key_header_redaction(repo):
    marker = "-----BEGIN " + "PRIVATE KEY-----"
    write(repo, "README.md", marker)
    errors = Audit(repo).run()
    assert any("private key header at line 1" in e for e in errors)
    assert all(marker not in e for e in errors)
