"""Regression tests for the repository audit's structural checks."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pytest_bdd import given, scenario, then, when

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


@pytest.mark.requirement("SPEC-015", "VER-001", "VER-004")
def test_empty_repository_is_valid(repo):
    assert Audit(repo).run() == []


@pytest.mark.requirement("ASSET-001", "ASSET-004", "ASSET-008", "ASSET-012")
def test_linked_assets_are_valid(repo):
    add_pair(repo)
    assert Audit(repo).run() == []


@pytest.mark.requirement("ASSET-012")
def test_missing_reverse_link(repo):
    _, ds = add_pair(repo)
    ds["frameworks"] = []
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("missing Dataset reverse link" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-012")
def test_missing_forward_link(repo):
    fw, _ = add_pair(repo)
    fw["datasets"] = []
    dump(repo, "frameworks/fw/framework.yaml", fw)
    assert any("missing Framework forward link" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-020", "ASSET-022")
@pytest.mark.requirement("VER-004")
def test_dangling_external_reference(repo):
    dump(repo, "scripts/references.yaml", {"gone.py": [{"title": "x", "locator": "x"}]})
    assert any("unknown or invalid asset path" in e for e in Audit(repo).run())


@pytest.mark.requirement("VER-004")
def test_bad_script_and_duplicate_yaml(repo):
    write(repo, "scripts/broken.py", "def :")
    write(repo, "libs/references.yaml", "a: []\na: []\n")
    errors = Audit(repo).run()
    assert any("invalid Python source" in e for e in errors)
    assert any("duplicate mapping key" in e for e in errors)


@pytest.mark.requirement("SNAP-003", "SNAP-006")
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
@pytest.mark.requirement("ASSET-005")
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
@pytest.mark.requirement("ASSET-009")
def test_dataset_semantics_required(repo, key):
    _, ds = add_pair(repo)
    del ds[key]
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any(key in error for error in Audit(repo).run())


@pytest.mark.requirement("DATA-003")
def test_dataset_availability_and_inline_schema(repo):
    _, ds = add_pair(repo)
    ds["availability"] = {"timestamp": "session date"}
    ds["schema"] = {"fields": {"date": ""}}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    errors = Audit(repo).run()
    assert any("availability.known_at" in error for error in errors)
    assert any("schema field names" in error for error in errors)


@pytest.mark.requirement("DATA-003")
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
@pytest.mark.requirement("DATA-003")
def test_invalid_schema_path(repo, value):
    _, ds = add_pair(repo)
    ds["schema"] = {"path": value}
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("schema.path" in error for error in Audit(repo).run())


@pytest.mark.requirement("DATA-003")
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


@pytest.mark.requirement("ARCH-030", "VER-001", "VER-002", "VER-003")
def test_root_layout_and_ignored_paths(repo):
    write(repo, "outputs/local/result.txt", "local output")
    write(repo, ".venv/ignore.txt", "local environment")
    assert Audit(repo).run() == []
    write(repo, "unapproved.txt", "unexpected")
    assert any("unexpected repository root entry" in e for e in Audit(repo).run())
    (repo / "AGENTS.md").unlink()
    assert any("AGENTS.md" in e for e in Audit(repo).run())


@pytest.mark.parametrize(
    "path",
    ["specs/repository/example.md", "features/repository/example.feature"],
)
@pytest.mark.requirement("ARCH-030", "SPEC-014", "VER-001")
def test_optional_specification_roots(repo, path):
    content = specification_body("FIX-001") if path.endswith(".md") else "fixture"
    write(repo, path, content)
    assert Audit(repo).run() == []


@pytest.mark.parametrize("name", ["specs", "features"])
@pytest.mark.requirement("ARCH-030", "SPEC-014", "VER-001")
def test_specification_root_must_be_directory(repo, name):
    write(repo, name, "not a directory")
    assert any(
        name in error and "expected directory" in error for error in Audit(repo).run()
    )


@pytest.mark.requirement("VER-003")
def test_symlink_ancestor_is_rejected(repo, tmp_path):
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("test", encoding="utf-8")
    (repo / "scripts" / "escape.py").symlink_to(outside)
    assert any("symlink" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-002")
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
@pytest.mark.requirement("SNAP-005")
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


@pytest.mark.requirement("DEP-009")
def test_script_lock_pair(repo):
    write(repo, "scripts/plain.py", "print(1)\n")
    assert Audit(repo).run() == []
    write(
        repo,
        "scripts/isolated.py",
        '# /// script\n# requires-python = ">=3.13.5,<3.14"\n# dependencies = []\n# ///\n',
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


@pytest.mark.requirement("VER-016")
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


@pytest.mark.requirement("VER-002")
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


@pytest.mark.requirement("DEP-009")
def test_invalid_pep723_metadata_and_lock(repo):
    write(repo, "scripts/isolated.py", "# /// script\n# invalid\n# ///\n")
    write(repo, "scripts/isolated.py.lock", "version = 1\n")
    assert any("invalid PEP 723 metadata" in e for e in Audit(repo).run())
    write(repo, "scripts/isolated.py", "# /// script\n# dependencies = []\n# ///\n")
    write(repo, "scripts/isolated.py.lock", "invalid")
    assert any("invalid script lock TOML" in e for e in Audit(repo).run())


@pytest.mark.requirement("VER-016")
def test_private_key_header_redaction(repo):
    marker = "-----BEGIN " + "PRIVATE KEY-----"
    write(repo, "README.md", marker)
    errors = Audit(repo).run()
    assert any("private key header at line 1" in e for e in errors)
    assert all(marker not in e for e in errors)


def commit_tree(repo):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()


def snapshot_record(ident="SNAP"):
    return {
        "id": ident,
        "dataset_version": "1.0",
        "source_id": "test",
        "acquired_at": "2025-01-01T00:00:00Z",
        "coverage": {"start": "2024-01-01", "end": "2024-01-02"},
        "sha256": "a" * 64,
        "validation": {"integrity": "unverified", "point_in_time": "unverified"},
    }


def stage_tree(repo):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)


@pytest.fixture
def history(repo):
    add_pair(repo)
    snap = "datasets/ds/snapshots/SNAP.yaml"
    dump(repo, snap, snapshot_record())
    write(repo, "scripts/example.py", "print(1)\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    base = commit_tree(repo)
    return repo, base, snap


def result_record(base, execution="run-1"):
    return {
        "asset": "scripts/example.py",
        "git_commit": base,
        "execution_id": execution,
        "datasets": [{"id": "ds", "snapshot": "SNAP"}],
        "command": "uv run python -m scripts.example",
        "sha256": "b" * 64,
    }


def version_2_result_record(base, execution="run-v2"):
    record = result_record(base, execution)
    record["schema_version"] = 2
    record["sha256_scope"] = "result_record_canonical_json_v1"
    record["result_record"] = {
        "summary": {"conclusion": "synthetic fixture; no empirical claim"},
        "hypothesis_results": [{"id": "H01", "status": "inconclusive"}],
        "candidate_records": [
            {
                "candidate_id": "candidate-1",
                "configuration": {"seed": 17},
                "status": "completed",
            },
            {
                "candidate_id": "candidate-2",
                "configuration": {"seed": 18},
                "status": "failed",
            },
        ],
        "execution_conditions": {"environment": "synthetic", "seed": 17},
        "independent_reproduction": {
            "status": "passed",
            "paired_execution_ids": ["run-a", "run-b"],
        },
    }
    record["sha256"] = hashlib.sha256(
        json.dumps(
            record["result_record"],
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    record["execution_evidence"] = {
        "manifest_sha256": "c" * 64,
        "output_files": [
            {
                "path": "result.json",
                "sha256": "d" * 64,
                "integrity_verified": True,
                "disposition": "discarded_after_required_gates",
                "retrievable": False,
            }
        ],
    }
    return record


@pytest.mark.requirement("RESULT-006", "RESULT-007")
def test_result_history_and_rename(history):
    repo, base, _ = history
    record = result_record(base)
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert Audit(repo).run(base) == []
    recorded = commit_tree(repo)
    (repo / "scripts/example.py").rename(repo / "scripts/renamed.py")
    stage_tree(repo)
    assert Audit(repo).run(recorded) == []
    (repo / "outputs/index/run.yaml").unlink()
    stage_tree(repo)
    assert any("result index removal" in e for e in Audit(repo).run(recorded))


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("git_commit", "main", "full Git commit"),
        ("git_commit", "0" * 40, "historical commit unavailable"),
        ("asset", "../escape.py", "safe repository-relative"),
        ("asset", "scripts/absent.py", "historical asset missing"),
        ("sha256", "bad", "result sha256"),
        ("datasets", [{"id": "ds", "snapshot": "MISSING"}], "metadata file missing"),
    ],
)
def test_invalid_result_reference(history, field, value, error):
    repo, base, _ = history
    record = result_record(base)
    record[field] = value
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert any(error in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-003", "RESULT-004")
def test_result_empty_datasets_and_duplicate_id(history):
    repo, base, _ = history
    record = result_record(base)
    record["datasets"] = []
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert Audit(repo).run(base) == []
    dump(repo, "outputs/index/duplicate.yaml", record)
    stage_tree(repo)
    assert any("duplicate execution_id" in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-009", "RESULT-010")
def test_version_2_result_record_validates_canonical_hash_and_disposition(history):
    repo, base, _ = history
    record = version_2_result_record(base)
    dump(repo, "outputs/index/run-v2.yaml", record)
    stage_tree(repo)
    assert Audit(repo).run(base) == []


@pytest.mark.requirement("RESULT-009")
def test_version_2_result_record_rejects_mismatched_canonical_hash(history):
    repo, base, _ = history
    record = version_2_result_record(base)
    record["sha256"] = "0" * 64
    dump(repo, "outputs/index/run-v2.yaml", record)
    stage_tree(repo)
    assert any(
        "result_record canonical sha256 mismatch" in e for e in Audit(repo).run(base)
    )


@pytest.mark.requirement("RESULT-010")
def test_version_2_result_record_rejects_discarded_output_as_retrievable(history):
    repo, base, _ = history
    record = version_2_result_record(base)
    record["execution_evidence"]["output_files"][0]["retrievable"] = True
    dump(repo, "outputs/index/run-v2.yaml", record)
    stage_tree(repo)
    assert any(
        "discarded output cannot be retrievable" in e for e in Audit(repo).run(base)
    )


@pytest.mark.requirement("RESULT-007")
def test_result_bytes_immutable(history):
    repo, base, _ = history
    path = "outputs/index/run.yaml"
    dump(repo, path, result_record(base))
    recorded = commit_tree(repo)
    original = (repo / path).read_text(encoding="utf-8")
    write(repo, path, "# edited\n" + original)
    stage_tree(repo)
    assert any("result index is immutable" in e for e in Audit(repo).run(recorded))


@pytest.mark.requirement("VER-005")
def test_change_missing_base(history):
    repo, _, _ = history
    assert any("historical commit unavailable" in e for e in Audit(repo).run("0" * 40))
    assert any("full Git commit" in e for e in Audit(repo).run(""))


@pytest.mark.requirement("SNAP-015")
def test_snapshot_change_and_evidence(history):
    repo, base, path = history
    data = snapshot_record()
    data["sha256"] = "c" * 64
    dump(repo, path, data)
    assert any("Snapshot identity/content" in e for e in Audit(repo).run(base))
    data = snapshot_record()
    data["validation"]["integrity"] = "passed"
    dump(repo, path, data)
    assert any("metadata change needs evidence" in e for e in Audit(repo).run(base))
    data["validation_evidence"] = "Fixture verified by independent hash comparison"
    dump(repo, path, data)
    audit = Audit(repo)
    assert audit.run(base) == []
    assert any("verify metadata correction evidence" in e for e in audit.reviews)
    data["validation"]["point_in_time"] = "passed"
    verified = commit_tree(repo)
    data["validation"]["integrity"] = "failed"
    dump(repo, path, data)
    assert any("metadata change needs evidence" in e for e in Audit(repo).run(verified))


@pytest.mark.requirement("SNAP-019", "SNAP-020")
def test_snapshot_removal_exception(history):
    repo, base, path = history
    (repo / path).unlink()
    stage_tree(repo)
    assert any("explicit approval" in e for e in Audit(repo).run(base))
    assert Audit(repo).run(base, [path], "Approved fixture removal") == []
    dump(repo, path, snapshot_record())
    dump(repo, "outputs/index/run.yaml", result_record(base))
    recorded = commit_tree(repo)
    (repo / path).unlink()
    stage_tree(repo)
    errors = Audit(repo).run(recorded, [path], "Requested fixture removal")
    assert any("referenced Snapshot removal" in e for e in errors)


@pytest.mark.requirement("SNAP-008", "SNAP-012", "SNAP-020")
def test_members_and_lineage(history):
    repo, base, source = history
    path = "datasets/ds/snapshots/DERIVED.yaml"
    data = snapshot_record("DERIVED")
    data["members"] = [{"path": "part/one.csv", "sha256": "d" * 64}]
    data["lineage"] = {
        "git_commit": base,
        "upstream": [{"id": "ds", "snapshot": "SNAP"}],
        "parameters": {"window": 5},
        "transformation": "Fixture transformation",
    }
    dump(repo, path, data)
    stage_tree(repo)
    assert Audit(repo).run(base) == []
    derived = commit_tree(repo)
    data["members"].append(data["members"][0].copy())
    data["lineage"]["upstream"][0]["snapshot"] = "ABSENT"
    dump(repo, path, data)
    errors = Audit(repo).run(derived)
    assert any("duplicate member path" in e for e in errors)
    assert any("historical regular metadata file missing" in e for e in errors)
    assert any("Snapshot identity/content" in e for e in errors)
    (repo / source).unlink()
    stage_tree(repo)
    errors = Audit(repo).run(derived, [source], "Requested fixture removal")
    assert any("referenced Snapshot removal" in e for e in errors)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "a/../b", "a//b"])
@pytest.mark.requirement("SNAP-008")
def test_manifest_paths(history, name):
    repo, base, path = history
    data = snapshot_record()
    data["members"] = [{"path": name, "sha256": "a" * 64}]
    dump(repo, path, data)
    assert any("invalid member path" in e for e in Audit(repo).run(base))


@pytest.mark.requirement("DEP-007")
def test_dependency_valid_and_reverse(repo):
    add_pair(repo)
    write(repo, "libs/a.py", "import json\nfrom libs import b\n")
    write(repo, "libs/b.py", "import math\n")
    write(repo, "scripts/strategy.py", "from libs import a\nimport fw\n")
    write(repo, "frameworks/fw/src/fw/__init__.py", "from libs import a\n")
    assert Audit(repo).run() == []
    write(repo, "libs/b.py", "from scripts import strategy\nimport fw\n")
    errors = Audit(repo).run()
    assert any("forbidden Lib dependency on scripts.strategy" in e for e in errors)
    assert any("forbidden Lib dependency on frameworks.fw" in e for e in errors)


@pytest.mark.parametrize("multi", [False, True])
@pytest.mark.requirement("DEP-007")
def test_dependency_cycles(repo, multi):
    write(repo, "libs/a/__init__.py", "from .. import b\n")
    write(repo, "libs/b.py", "from . import c\n" if multi else "import libs.a\n")
    if multi:
        write(repo, "libs/c.py", "from libs import a\n")
    errors = Audit(repo).run()
    assert any("Lib dependency cycle" in e for e in errors)


@pytest.mark.requirement("DEP-007")
def test_cross_framework_and_external_import(repo):
    add_pair(repo)
    data = {"id": "other", "description": "Fixture", "datasets": [], "references": []}
    dump(repo, "frameworks/other/framework.yaml", data)
    write(repo, "frameworks/other/README.md", "fixture")
    write(repo, "frameworks/other/pyproject.toml", '[project]\nname = "other"\n')
    write(repo, "frameworks/other/uv.lock", "version = 1\n")
    write(repo, "frameworks/other/src/other/__init__.py", "import json\n")
    write(repo, "frameworks/other/tests/test_other.py", "def test_other():\n    pass\n")
    write(repo, "frameworks/fw/src/fw/__init__.py", "import external_missing\n")
    assert Audit(repo).run() == []
    write(repo, "frameworks/fw/src/fw/__init__.py", "from other import feature\n")
    assert any("direct cross-Framework dependency" in e for e in Audit(repo).run())


@pytest.mark.requirement("SNAP-009")
def test_canonical_member_manifest(history):
    repo, base, _ = history
    path = "datasets/ds/snapshots/COLLECTION.yaml"
    data = snapshot_record("COLLECTION")
    members = [
        {"path": "b.csv", "sha256": "A" * 64},
        {"path": "a.csv", "sha256": "b" * 64},
    ]
    data["members"] = members
    data["hash_scope"] = "manifest"
    canonical = [
        {"path": "a.csv", "sha256": "b" * 64},
        {"path": "b.csv", "sha256": "a" * 64},
    ]
    raw = json.dumps(
        canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    data["sha256"] = hashlib.sha256(raw).hexdigest()
    dump(repo, path, data)
    stage_tree(repo)
    assert Audit(repo).run(base) == []
    data["sha256"] = "f" * 64
    dump(repo, path, data)
    assert any("canonical manifest sha256 mismatch" in e for e in Audit(repo).run(base))
    del data["members"]
    dump(repo, path, data)
    assert any(
        "manifest hash_scope requires members" in e for e in Audit(repo).run(base)
    )


@pytest.mark.requirement("RESULT-006")
def test_unreachable_historical_commit(history):
    repo, base, _ = history
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-qb", "unmerged-fixture"], check=True
    )
    write(repo, "scripts/unmerged.py", "print(1)\n")
    unreachable = commit_tree(repo)
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "-q", "--detach", base], check=True
    )
    record = result_record(unreachable)
    record["asset"] = "scripts/unmerged.py"
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    errors = Audit(repo).run(base)
    assert any("not reachable from HEAD" in e for e in errors)


def specification_body(ident, title="Observable behavior", *, retired=False):
    body = (
        "# Fixture\n\nSpec category: Repository\n\n"
        "## Objective\n\nFixture objective.\n\n"
        "## Scope\n\nFixture scope.\n\n"
        f"## Requirements\n\n### {ident} — {title}\n\n"
    )
    if retired:
        body += "Status: RETIRED\n\nReason: Fixture retirement.\n\n"
    else:
        body += "The fixture MUST satisfy its contract.\n\n"
    body += "## Acceptance Criteria\n\n"
    if not retired:
        body += f"- {ident}: Method: manual-review — Review fixture.\n"
    return body


@pytest.mark.requirement("SPEC-009")
@pytest.mark.parametrize("retired", [False, True])
def test_duplicate_requirement_definitions(repo, retired):
    first = "specs/repository/first.md"
    second = "specs/repository/second.md"
    write(repo, first, specification_body("FIX-001", retired=retired))
    write(repo, second, specification_body("FIX-001"))
    errors = Audit(repo).run()
    assert any(
        "duplicate Requirement ID FIX-001" in error
        and first in error
        and second in error
        for error in errors
    ), errors


@pytest.mark.requirement("SPEC-009")
def test_duplicate_requirement_in_one_file(repo):
    path = "specs/repository/duplicate.md"
    write(
        repo,
        path,
        specification_body("FIX-001").replace(
            "## Acceptance Criteria",
            "### FIX-001 — Reused identity\n\n"
            "The fixture MUST be valid.\n\n## Acceptance Criteria",
        ),
    )
    assert any(
        "duplicate Requirement ID FIX-001" in error and path in error
        for error in Audit(repo).run()
    )


@pytest.mark.requirement("SPEC-009")
def test_duplicate_requirement_across_asset_scope(repo):
    add_pair(repo)
    first = "specs/repository/first.md"
    second = "datasets/ds/specs/second.md"
    write(repo, first, specification_body("FIX-001"))
    write(repo, second, specification_body("FIX-001"))
    assert any(
        "duplicate Requirement ID FIX-001" in error
        and first in error
        and second in error
        for error in Audit(repo).run()
    )


@pytest.mark.requirement("SPEC-009", "SPEC-003")
def test_unique_requirements_ignore_references_and_examples(repo, request):
    assert {
        ident
        for mark in request.node.iter_markers("requirement")
        for ident in mark.args
    } == {"SPEC-009", "SPEC-003"}
    write(repo, "specs/repository/first.md", specification_body("FIX-001"))
    write(
        repo,
        "specs/repository/second.md",
        specification_body("FIX-002").replace(
            "## Acceptance Criteria",
            "\nReferences FIX-001.\n"
            + "\n````markdown\n## Acceptance Criteria\n"
            + "```\n### FIX-001 — Example\n````\n"
            + "\n~~~markdown\n### FIX-001 — Example\n~~~\n"
            + "\n> ### FIX-001 — Quoted example\n"
            + "\n## Acceptance Criteria",
        )
        + "\n### FIX-001 — Not a definition\n",
    )
    write(repo, "docs/example.md", specification_body("FIX-001"))
    assert Audit(repo).run() == []


PILOT_FEATURE = "../features/repository/snapshot-immutability.feature"


@scenario(PILOT_FEATURE, "Reject an overwrite of the registered content hash")
def test_reject_snapshot_hash_overwrite():
    pass


@scenario(PILOT_FEATURE, "Register changed content under a new Snapshot ID")
def test_register_new_snapshot():
    pass


@scenario(PILOT_FEATURE, "Reject a change to the original Dataset version")
def test_reject_original_dataset_version_change():
    pass


@given("a registered Snapshot", target_fixture="snapshot_case")
def registered_snapshot(history):
    repo, base, path = history
    return repo, base, path, (repo / path).read_bytes()


@when("its registered content hash is changed")
def change_registered_hash(snapshot_case):
    repo, _, path, _ = snapshot_case
    data = snapshot_record()
    data["sha256"] = "c" * 64
    dump(repo, path, data)
    stage_tree(repo)


@when("changed content is registered under a new Snapshot ID")
def register_changed_content(snapshot_case):
    repo, _, path, _ = snapshot_case
    data = snapshot_record("NEW")
    data["sha256"] = "c" * 64
    new_path = (repo / path).with_name("NEW.yaml")
    dump(repo, new_path.relative_to(repo), data)
    stage_tree(repo)


@when("its original Dataset version is changed")
def change_original_version(snapshot_case):
    repo, _, path, _ = snapshot_case
    data = snapshot_record()
    data["dataset_version"] = "2.0"
    dump(repo, path, data)
    stage_tree(repo)


@then("the change audit rejects the protected change")
def reject_protected_change(snapshot_case):
    repo, base, _, _ = snapshot_case
    errors = Audit(repo).run(base)
    assert any("Snapshot identity/content/lineage is immutable" in e for e in errors)


@then("the change audit accepts the new Snapshot")
def accept_new_snapshot(snapshot_case):
    repo, base, path, _ = snapshot_case
    assert Audit(repo).run(base) == []
    assert (repo / path).with_name("NEW.yaml").is_file()


@then("the original manifest remains unchanged")
def preserve_original_manifest(snapshot_case):
    repo, _, path, original = snapshot_case
    assert (repo / path).read_bytes() == original


@pytest.mark.requirement("SPEC-002", "SPEC-008", "SPEC-018", "SPEC-022")
@pytest.mark.parametrize(
    ("old", "new", "diagnostic"),
    [
        ("## Scope", "## Description", "missing required section: Scope"),
        ("Spec category: Repository", "Spec category: Other", "invalid Spec category"),
        ("### FIX-001", "### fix-001", "invalid Requirement heading"),
        ("### FIX-001", "### FIX-000", "invalid Requirement heading"),
        (
            "- FIX-001: Method: manual-review — Review fixture.",
            "",
            "missing acceptance criterion for FIX-001",
        ),
        (
            "- FIX-001: Method: manual-review — Review fixture.",
            "- FIX-999: Method: manual-review — Review fixture.",
            "unknown Requirement ID FIX-999",
        ),
        ("Method: manual-review", "Method: invented", "invalid acceptance criterion"),
    ],
)
def test_specification_structure_rejects_invalid_contract(repo, old, new, diagnostic):
    write(
        repo,
        "specs/repository/fixture.md",
        specification_body("FIX-001").replace(old, new),
    )
    assert any(diagnostic in error for error in Audit(repo).run())


@pytest.mark.requirement("SPEC-018", "SPEC-011")
def test_retired_definition_without_active_criteria_is_valid(repo):
    write(
        repo, "specs/repository/retired.md", specification_body("FIX-001", retired=True)
    )
    assert Audit(repo).run() == []


@pytest.mark.requirement("SPEC-011")
def test_retired_definition_rejects_active_criterion(repo):
    write(
        repo,
        "specs/repository/retired.md",
        specification_body("FIX-001", retired=True)
        + "- FIX-001: Method: manual-review — Review fixture.\n",
    )
    assert any("retired Requirement ID FIX-001" in e for e in Audit(repo).run())


@pytest.mark.requirement("SPEC-011")
def test_retirement_requires_reason_and_valid_replacement(repo):
    path = "specs/repository/retired.md"
    body = specification_body("FIX-001", retired=True)
    write(repo, path, body.replace("Reason: Fixture retirement.", "Reason:"))
    assert any("retirement requires a reason" in e for e in Audit(repo).run())
    write(
        repo,
        path,
        body.replace(
            "Reason: Fixture retirement.",
            "Reason: Fixture retirement.\nReplaced-by: FIX-999",
        ),
    )
    assert any("unknown replacement ID FIX-999" in e for e in Audit(repo).run())


@pytest.mark.requirement("SPEC-010", "SPEC-011")
def test_requirement_history_disallows_silent_deletion_or_reactivation(history):
    repo, _, _ = history
    path = "specs/repository/fixture.md"
    write(repo, path, specification_body("FIX-001"))
    before = commit_tree(repo)
    (repo / path).unlink()
    stage_tree(repo)
    assert any("Requirement ID removed: FIX-001" in e for e in Audit(repo).run(before))
    write(repo, path, specification_body("FIX-001", retired=True))
    stage_tree(repo)
    assert Audit(repo).run(before) == []
    retired = commit_tree(repo)
    write(repo, path, specification_body("FIX-001"))
    assert any(
        "retired Requirement ID reactivated: FIX-001" in e
        for e in Audit(repo).run(retired)
    )


@pytest.mark.requirement("SPEC-010")
def test_requirement_history_allows_stable_identity_move(history):
    repo, _, _ = history
    path = "specs/repository/fixture.md"
    write(repo, path, specification_body("FIX-001"))
    before = commit_tree(repo)
    (repo / path).rename(repo / "specs/repository/renamed.md")
    stage_tree(repo)
    assert Audit(repo).run(before) == []


@pytest.mark.requirement("ARCH-027")
@pytest.mark.parametrize("name", ["manage-spec", "run-experiment"])
def test_new_governance_skill_is_required(repo, name):
    path = f".agents/skills/{name}/SKILL.md"
    target = repo / path
    if target.exists():
        target.unlink()
    assert any(
        path in error and "invalid skill" in error for error in Audit(repo).run()
    )


@pytest.mark.requirement("ARCH-027")
@pytest.mark.parametrize("name", ["manage-spec", "run-experiment"])
def test_new_governance_skill_manifest_must_match_name(repo, name):
    path = f".agents/skills/{name}/SKILL.md"
    write(
        repo, path, "---\nname: incorrect\ndescription: Fixture\n---\nInstructions.\n"
    )
    assert any(
        path in error and "invalid skill" in error for error in Audit(repo).run()
    )


@pytest.mark.requirement("ASSET-001")
@pytest.mark.parametrize(
    "relative",
    ["README.md", "framework.yaml", "pyproject.toml", "uv.lock", "src", "tests"],
)
def test_framework_required_path(repo, relative):
    add_pair(repo)
    path = repo / "frameworks/fw" / relative
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    errors = Audit(repo).run()
    assert any(f"frameworks/fw/{relative}" in error for error in errors), errors


@pytest.mark.requirement("ASSET-003")
@pytest.mark.parametrize("kind", ["framework", "dataset"])
@pytest.mark.parametrize("invalid_directory", [False, True])
def test_asset_identity_rejects_mismatch_or_invalid_directory(
    repo, kind, invalid_directory
):
    fw, ds = add_pair(repo)
    data, name = (fw, "fw") if kind == "framework" else (ds, "ds")
    folder = repo / f"{kind}s" / name
    if invalid_directory:
        target = folder.with_name("Invalid ID")
        folder.rename(target)
        folder = target
        data["id"] = target.name
    else:
        data["id"] = "different"
    dump(repo, folder.relative_to(repo) / f"{kind}.yaml", data)
    assert any(
        "id must match the stable directory name" in error
        for error in Audit(repo).run()
    )


@pytest.mark.requirement("ASSET-004")
@pytest.mark.parametrize("field", ["id", "description", "datasets", "references"])
def test_framework_missing_metadata_field(repo, field):
    fw, _ = add_pair(repo)
    del fw[field]
    dump(repo, "frameworks/fw/framework.yaml", fw)
    errors = Audit(repo).run()
    expected = {
        "id": "id must match",
        "description": "description must",
        "datasets": "relationships must be a list",
        "references": "references must be a list",
    }[field]
    assert any("frameworks/fw/framework.yaml" in e and expected in e for e in errors)


@pytest.mark.requirement("ASSET-005")
def test_library_only_framework_can_omit_entrypoint(repo):
    fw, _ = add_pair(repo)
    assert "entrypoint" not in fw
    assert Audit(repo).run() == []


@pytest.mark.requirement("ASSET-008")
def test_dataset_registration_without_snapshot_or_data(repo):
    _, ds = add_pair(repo)
    assert not (repo / "datasets/ds/snapshots").exists()
    assert not (repo / "datasets/ds/data").exists()
    assert Audit(repo).run() == []
    (repo / "datasets/ds/dataset.yaml").unlink()
    assert any("datasets/ds/dataset.yaml" in e for e in Audit(repo).run())
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert Audit(repo).run() == []


@pytest.mark.requirement("ASSET-009")
@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("id", "id must match"),
        ("version", "version must"),
        ("description", "description must"),
        ("frequency", "frequency must"),
        ("timezone", "timezone must"),
        ("format", "format must"),
        ("sources", "sources must be a list"),
        ("frameworks", "relationships must be a list"),
        ("references", "references must be a list"),
        ("price_adjustment", "price_adjustment must"),
        ("availability", "availability must be a mapping"),
        ("schema", "schema must specify"),
    ],
)
def test_dataset_missing_metadata_field(repo, field, expected):
    _, ds = add_pair(repo)
    del ds[field]
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any(
        "datasets/ds/dataset.yaml" in e and expected in e for e in Audit(repo).run()
    )


@pytest.mark.requirement("ASSET-010")
@pytest.mark.parametrize(
    ("sources", "expected"),
    [
        ([], "at least one source"),
        ({}, "sources must be a list"),
        (["fixture"], "sources entries must be mappings"),
        ([{"provider": "fixture"}], "id must be a nonempty string"),
        ([{"id": "test", "provider": ""}], "provider must be a nonempty string"),
        (
            [{"id": "test", "provider": "a"}, {"id": "test", "provider": "b"}],
            "duplicate source id",
        ),
    ],
)
def test_invalid_dataset_source_records(repo, sources, expected):
    _, ds = add_pair(repo)
    ds["sources"] = sources
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any(
        "datasets/ds/dataset.yaml" in e and expected in e for e in Audit(repo).run()
    )


@pytest.mark.requirement("ASSET-011", "ASSET-012")
@pytest.mark.parametrize(
    ("forward", "reverse"),
    [("uses", "used-by"), ("produces", "produced-by"), ("supports", "supported-by")],
)
def test_valid_relationship_pairs(repo, forward, reverse):
    fw, ds = add_pair(repo)
    fw["datasets"] = [{"id": "ds", "relation": forward}]
    ds["frameworks"] = [{"id": "fw", "relation": reverse}]
    dump(repo, "frameworks/fw/framework.yaml", fw)
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert Audit(repo).run() == []


@pytest.mark.requirement("ASSET-011")
@pytest.mark.parametrize(
    ("relationships", "expected"),
    [
        ({}, "relationships must be a list"),
        (["ds"], "relationships entries must be mappings"),
        ([{"relation": "uses"}], "relationship id is invalid"),
        ([{"id": "ds"}], "invalid relationship relation"),
        ([{"id": "ds", "relation": "unknown"}], "invalid relationship relation"),
    ],
)
def test_malformed_relationships(repo, relationships, expected):
    fw, _ = add_pair(repo)
    fw["datasets"] = relationships
    dump(repo, "frameworks/fw/framework.yaml", fw)
    assert any(expected in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-012")
@pytest.mark.parametrize("side", ["framework", "dataset"])
@pytest.mark.parametrize("duplicate", [False, True])
def test_dangling_and_duplicate_relationships(repo, side, duplicate):
    fw, ds = add_pair(repo)
    if side == "framework":
        records = fw["datasets"]
        path, data = "frameworks/fw/framework.yaml", fw
    else:
        records = ds["frameworks"]
        path, data = "datasets/ds/dataset.yaml", ds
    if duplicate:
        records.append(records[0].copy())
        expected = "duplicate relationship"
    else:
        records[0]["id"] = "missing"
        expected = (
            "missing Dataset reverse link"
            if side == "framework"
            else "missing Framework forward link"
        )
    dump(repo, path, data)
    assert any(path in e and expected in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-014")
def test_lib_shape(repo):
    write(repo, "libs/valid.py", "VALUE = 1\n")
    write(repo, "libs/package/__init__.py", "VALUE = 1\n")
    assert Audit(repo).run() == []
    write(repo, "libs/invalid/data.txt", "fixture")
    assert any("libs/invalid/__init__.py" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-016")
def test_script_shape(repo):
    write(repo, "scripts/valid.py", "print(1)\n")
    assert Audit(repo).run() == []
    write(repo, "scripts/package/__init__.py", "print(1)\n")
    assert any("unexpected entry in scripts" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-020")
@pytest.mark.parametrize("kind", ["framework", "dataset", "libs", "scripts"])
def test_reference_container_shape(repo, kind):
    fw, ds = add_pair(repo)
    ref = {"title": "fixture", "locator": "https://example.invalid"}
    if kind in {"framework", "dataset"}:
        data, name = (fw, "fw") if kind == "framework" else (ds, "ds")
        path = f"{kind}s/{name}/{kind}.yaml"
        data["references"] = [ref]
        dump(repo, path, data)
        assert Audit(repo).run() == []
        data["references"] = ref
        dump(repo, path, data)
    else:
        write(repo, f"{kind}/valid.py", "VALUE = 1\n")
        path = f"{kind}/references.yaml"
        dump(repo, path, {"valid.py": [ref]})
        assert Audit(repo).run() == []
        dump(repo, path, {"valid.py": ref})
    assert any(
        path in e and "references must be a list" in e for e in Audit(repo).run()
    )


@pytest.mark.requirement("ASSET-021")
def test_reference_required_and_optional_fields(repo):
    write(repo, "libs/valid.py", "VALUE = 1\n")
    path = "libs/references.yaml"
    ref = {
        "title": "fixture",
        "locator": "note",
        "type": "obsidian",
        "vault": "fixture",
        "relation": "documents",
        "version": "1",
    }
    dump(repo, path, {"valid.py": [ref]})
    assert Audit(repo).run() == []
    for field in ("title", "locator", "vault"):
        invalid = ref.copy()
        del invalid[field]
        dump(repo, path, {"valid.py": [invalid]})
        assert any(f"{field} must be a nonempty string" in e for e in Audit(repo).run())


@pytest.mark.requirement("ASSET-022")
@pytest.mark.parametrize("kind", ["libs", "scripts"])
@pytest.mark.parametrize("key", ["/valid.py", "../valid.py", "absent.py"])
def test_invalid_reference_key(repo, kind, key):
    write(repo, f"{kind}/valid.py", "VALUE = 1\n")
    path = f"{kind}/references.yaml"
    dump(repo, path, {key: [{"title": "fixture", "locator": "note"}]})
    assert any(
        path in e and "unknown or invalid asset path" in e for e in Audit(repo).run()
    )


@pytest.mark.requirement("DATA-003")
@pytest.mark.parametrize(
    "schema", [None, {}, {"fields": {}, "path": "schema.yaml"}, {"fields": {}}]
)
def test_missing_or_ambiguous_schema(repo, schema):
    _, ds = add_pair(repo)
    if schema is None:
        del ds["schema"]
    else:
        ds["schema"] = schema
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("schema" in e for e in Audit(repo).run())


@pytest.mark.requirement("DATA-001")
@pytest.mark.parametrize("value", [None, "", "   ", 1])
def test_adjustment_missing_or_invalid(repo, value):
    _, ds = add_pair(repo)
    if value is None:
        del ds["price_adjustment"]
    else:
        ds["price_adjustment"] = value
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any("price_adjustment must" in e for e in Audit(repo).run())


@pytest.mark.requirement("DATA-002")
@pytest.mark.parametrize("key", ["timestamp", "known_at"])
@pytest.mark.parametrize("value", [None, "", "   ", 1])
def test_availability_missing_or_invalid(repo, key, value):
    _, ds = add_pair(repo)
    if value is None:
        del ds["availability"][key]
    else:
        ds["availability"][key] = value
    dump(repo, "datasets/ds/dataset.yaml", ds)
    assert any(f"availability.{key} must" in e for e in Audit(repo).run())


@pytest.mark.requirement("DEP-003")
@pytest.mark.parametrize(
    ("file", "content", "expected"),
    [
        ("pyproject.toml", "invalid", "invalid project TOML"),
        ("pyproject.toml", "[project]\n", "missing project.name"),
        ("pyproject.toml", '[project]\nname = ""\n', "missing project.name"),
        ("uv.lock", "invalid", "invalid lock TOML"),
        ("uv.lock", 'version = "1"\n', "missing integer lock version"),
        ("uv.lock", "version = true\n", "missing integer lock version"),
    ],
)
def test_framework_toml_validation(repo, file, content, expected):
    add_pair(repo)
    assert Audit(repo).run() == []
    write(repo, f"frameworks/fw/{file}", content)
    assert any(expected in e for e in Audit(repo).run())


@pytest.mark.requirement("RESULT-003")
@pytest.mark.parametrize(
    "path", ["outputs/index/nested/run.yaml", "outputs/index/run.json"]
)
def test_invalid_result_index_location(history, path):
    repo, base, _ = history
    dump(repo, path, result_record(base))
    stage_tree(repo)
    assert any(
        "expected a flat formal result YAML index" in e for e in Audit(repo).run(base)
    )


@pytest.mark.requirement("RESULT-004")
@pytest.mark.parametrize(
    "field", ["asset", "git_commit", "execution_id", "command", "sha256"]
)
@pytest.mark.parametrize("missing", [False, True])
def test_result_required_field(history, field, missing):
    repo, base, _ = history
    record = result_record(base)
    if missing:
        del record[field]
    else:
        record[field] = ""
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert any(f"{field} must be a nonempty string" in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-004")
@pytest.mark.parametrize("value", [None, {}, "SNAP"])
def test_result_dataset_list(history, value):
    repo, base, _ = history
    record = result_record(base)
    record["datasets"] = value
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert any("datasets must be a list" in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-005")
@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("asset", "../escape.py", "safe repository-relative"),
        ("asset", "/scripts/example.py", "safe repository-relative"),
        ("sha256", "g" * 64, "result sha256"),
        ("sha256", "a" * 63, "result sha256"),
    ],
)
def test_result_hash_and_safe_asset_path(history, field, value, expected):
    repo, base, _ = history
    record = result_record(base)
    record[field] = value
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert any(expected in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-006")
@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("git_commit", "main", "full Git commit"),
        ("git_commit", "0" * 40, "historical commit unavailable"),
        ("asset", "scripts/absent.py", "historical asset missing"),
        ("datasets", [{"id": "ds", "snapshot": "ABSENT"}], "metadata file missing"),
    ],
)
def test_result_pinned_reference_resolution(history, field, value, expected):
    repo, base, _ = history
    record = result_record(base)
    record[field] = value
    dump(repo, "outputs/index/run.yaml", record)
    stage_tree(repo)
    assert any(expected in e for e in Audit(repo).run(base))


@pytest.mark.requirement("RESULT-007")
def test_result_correction_preserves_original(history):
    repo, base, _ = history
    original = "outputs/index/run.yaml"
    dump(repo, original, result_record(base))
    recorded = commit_tree(repo)
    before = (repo / original).read_bytes()
    correction = result_record(base, "run-2")
    correction["sha256"] = "c" * 64
    dump(repo, "outputs/index/run-2.yaml", correction)
    stage_tree(repo)
    assert Audit(repo).run(recorded) == []
    assert (repo / original).read_bytes() == before


@pytest.mark.requirement("SNAP-002")
@pytest.mark.parametrize(
    ("filename", "ident", "expected"),
    [
        ("SNAP.yaml", "other", "snapshot id must match filename"),
        ("bad id.yaml", "bad id", "invalid Snapshot ID"),
        ("_bad.yaml", "_bad", "invalid Snapshot ID"),
    ],
)
def test_snapshot_identity(repo, filename, ident, expected):
    add_pair(repo)
    dump(repo, f"datasets/ds/snapshots/{filename}", snapshot_record(ident))
    assert any(expected in e for e in Audit(repo).run())


@pytest.mark.requirement("SNAP-003")
@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("dataset_version", "dataset_version must"),
        ("source_id", "source_id must"),
        ("acquired_at", "acquired_at must"),
        ("coverage", "coverage must be a mapping"),
        ("sha256", "sha256 must"),
        ("validation", "validation must be a mapping"),
    ],
)
def test_snapshot_required_fields(repo, field, expected):
    add_pair(repo)
    data = snapshot_record()
    del data[field]
    dump(repo, "datasets/ds/snapshots/SNAP.yaml", data)
    assert any(expected in e for e in Audit(repo).run())


@pytest.mark.requirement("SNAP-003")
@pytest.mark.parametrize("value", ["2024-01-01", "2024-01-01T00:00:00", "invalid"])
def test_snapshot_aware_acquisition(repo, value):
    add_pair(repo)
    data = snapshot_record()
    data["acquired_at"] = value
    dump(repo, "datasets/ds/snapshots/SNAP.yaml", data)
    assert any("acquired_at must be a timezone-aware" in e for e in Audit(repo).run())


@pytest.mark.requirement("SNAP-004")
@pytest.mark.parametrize("key", ["integrity", "point_in_time"])
@pytest.mark.parametrize(
    "value", ["passed", "failed", "unverified", "PASS", None, True]
)
def test_snapshot_validation_vocabulary(repo, key, value):
    add_pair(repo)
    data = snapshot_record()
    if value is None:
        del data["validation"][key]
    else:
        data["validation"][key] = value
    dump(repo, "datasets/ds/snapshots/SNAP.yaml", data)
    errors = Audit(repo).run()
    if value in ("passed", "failed", "unverified"):
        assert errors == []
    else:
        assert any(
            f"validation.{key} must be passed, failed or unverified" in e
            for e in errors
        )


@pytest.mark.requirement("SNAP-006")
@pytest.mark.parametrize("value", [None, "a" * 63, "g" * 64, 42])
def test_snapshot_invalid_hash(repo, value):
    add_pair(repo)
    data = snapshot_record()
    if value is None:
        del data["sha256"]
    else:
        data["sha256"] = value
    dump(repo, "datasets/ds/snapshots/SNAP.yaml", data)
    assert any("sha256 must be 64 hex digits" in e for e in Audit(repo).run())


@pytest.mark.requirement("SNAP-008")
@pytest.mark.parametrize(
    ("members", "expected"),
    [
        ([], "members must be a nonempty list"),
        ({}, "members must be a nonempty list"),
        (["file"], "invalid member path"),
        ([{"path": "file", "sha256": "g" * 64}], "invalid member SHA-256"),
        ([{"path": "file"}], "invalid member SHA-256"),
    ],
)
def test_snapshot_invalid_member_records(history, members, expected):
    repo, base, path = history
    data = snapshot_record()
    data["members"] = members
    dump(repo, path, data)
    assert any(expected in e for e in Audit(repo).run(base))


def valid_lineage(base):
    return {
        "git_commit": base,
        "upstream": [{"id": "ds", "snapshot": "SNAP"}],
        "parameters": {},
        "transformation": "Fixture transformation",
    }


@pytest.mark.requirement("SNAP-011")
@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("git_commit", None, "full Git commit"),
        ("parameters", None, "lineage.parameters must be a mapping"),
        ("parameters", [], "lineage.parameters must be a mapping"),
        ("transformation", None, "lineage.transformation must be nonempty"),
        ("transformation", "", "lineage.transformation must be nonempty"),
        ("upstream", None, "lineage.upstream must be a nonempty list"),
        ("upstream", [], "lineage.upstream must be a nonempty list"),
    ],
)
def test_lineage_required_fields(history, field, value, expected):
    repo, base, _ = history
    data = snapshot_record("DERIVED")
    lineage = valid_lineage(base)
    if value is None:
        del lineage[field]
    else:
        lineage[field] = value
    data["lineage"] = lineage
    dump(repo, "datasets/ds/snapshots/DERIVED.yaml", data)
    stage_tree(repo)
    assert any(expected in e for e in Audit(repo).run(base))


@pytest.mark.requirement("SNAP-011")
def test_lineage_requires_mapping(history):
    repo, base, _ = history
    data = snapshot_record("DERIVED")
    data["lineage"] = []
    dump(repo, "datasets/ds/snapshots/DERIVED.yaml", data)
    stage_tree(repo)
    assert any("lineage must be a mapping" in e for e in Audit(repo).run(base))


@pytest.mark.requirement("SNAP-012")
@pytest.mark.parametrize(
    "case", ["self", "duplicate", "missing_commit", "missing_snapshot"]
)
def test_lineage_rejects_unresolved_or_repeated_inputs(history, case):
    repo, base, _ = history
    data = snapshot_record("DERIVED")
    lineage = valid_lineage(base)
    input_record = lineage["upstream"][0]
    if case == "self":
        input_record["snapshot"] = "DERIVED"
    elif case == "duplicate":
        lineage["upstream"].append(input_record.copy())
    elif case == "missing_commit":
        input_record["git_commit"] = "0" * 40
    else:
        input_record["snapshot"] = "ABSENT"
    expected = {
        "self": "self or duplicate upstream",
        "duplicate": "self or duplicate upstream",
        "missing_commit": "historical commit unavailable",
        "missing_snapshot": "metadata file missing",
    }[case]
    data["lineage"] = lineage
    dump(repo, "datasets/ds/snapshots/DERIVED.yaml", data)
    stage_tree(repo)
    assert any(expected in e for e in Audit(repo).run(base))


@pytest.mark.requirement("SNAP-016")
def test_snapshot_other_metadata_correction(history):
    repo, base, path = history
    data = snapshot_record()
    data["description"] = "Corrected description"
    dump(repo, path, data)
    assert any(
        "metadata change needs evidence or reason" in e for e in Audit(repo).run(base)
    )
    data["change_reason"] = "First fixture correction"
    dump(repo, path, data)
    audit = Audit(repo)
    assert audit.run(base) == []
    assert any("verify metadata correction evidence" in e for e in audit.reviews)
    recorded = commit_tree(repo)
    data["description"] = "Second correction"
    dump(repo, path, data)
    assert any(
        "metadata change needs evidence or reason" in e
        for e in Audit(repo).run(recorded)
    )
    data["change_reason"] = "Second fixture correction"
    dump(repo, path, data)
    audit = Audit(repo)
    assert audit.run(recorded) == []
    assert any("verify metadata correction evidence" in e for e in audit.reviews)


@pytest.mark.requirement("VER-001", "VER-003")
@pytest.mark.parametrize("name", sorted(ROOT_FILES))
def test_required_root_file_missing(repo, name):
    (repo / name).unlink()
    assert any(
        name in e and "required regular file is missing" in e for e in Audit(repo).run()
    )


@pytest.mark.requirement("VER-002")
def test_standalone_candidate_ignores_local_caches(repo):
    for path in (
        ".venv/ignored.txt",
        ".pytest_cache/ignored.txt",
        ".ruff_cache/ignored.txt",
        "__pycache__/ignored.txt",
        "outputs/local/ignored.txt",
        "datasets/ds/raw/ignored.txt",
        "datasets/ds/cache/ignored.txt",
    ):
        write(repo, path, "ignored")
    add_pair(repo)
    audit = Audit(repo)
    assert audit.run() == []
    assert not any(p.name == "ignored.txt" for p in audit.paths)


@pytest.mark.requirement("VER-003")
def test_tracked_file_missing(repo):
    write(repo, "scripts/valid.py", "print(1)\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    commit_tree(repo)
    (repo / "scripts/valid.py").unlink()
    assert any(
        "tracked regular file missing or unsupported" in e for e in Audit(repo).run()
    )


def run_checker(repo, *args):
    checker = Path(__file__).resolve().parents[1] / "tools/check_repo.py"
    return subprocess.run(
        [sys.executable, str(checker), "--root", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


@pytest.mark.requirement("VER-004", "VER-005")
def test_checker_actual_exit_and_base_status(history):
    repo, base, _ = history
    result = run_checker(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Change Audit NOT RUN: no --base supplied" in result.stdout
    result = run_checker(repo, "--base", base)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Repository Change Audit passed." in result.stdout
    result = run_checker(repo, "--base", "0" * 40)
    assert result.returncode != 0
    assert "historical commit unavailable" in result.stdout
    write(repo, "scripts/example.py", "def :")
    result = run_checker(repo)
    assert result.returncode != 0
    assert "scripts/example.py: invalid Python source" in result.stdout


@pytest.mark.requirement("DEP-007")
@pytest.mark.parametrize(
    "import_statement", ["import scripts.target", "from scripts import target"]
)
@pytest.mark.parametrize("source_kind", ["framework", "script"])
def test_forbidden_direct_script_dependency(repo, import_statement, source_kind):
    add_pair(repo)
    write(repo, "scripts/target.py", "VALUE = 1\n")
    if source_kind == "framework":
        path = "frameworks/fw/src/fw/__init__.py"
        diagnostic = "forbidden Framework dependency on scripts.target"
    else:
        path = "scripts/source.py"
        diagnostic = "forbidden Script dependency on scripts.target"
    write(repo, path, import_statement + "\n")
    errors = Audit(repo).run()
    assert any(path in error and diagnostic in error for error in errors), errors


@pytest.mark.requirement("DEP-007")
def test_direct_script_cycle_is_rejected(repo):
    write(repo, "scripts/first.py", "from scripts import second\n")
    write(repo, "scripts/second.py", "from . import first\n")
    errors = Audit(repo).run()
    assert any(
        "scripts/first.py" in e and "forbidden Script dependency" in e for e in errors
    )
    assert any(
        "scripts/second.py" in e and "forbidden Script dependency" in e for e in errors
    )
    assert any(
        "Asset dependency cycle: scripts.first -> scripts.second -> scripts.first" in e
        and "line 1" in e
        for e in errors
    )


@pytest.mark.requirement("DEP-007")
def test_explicit_script_execution_coordination_is_not_an_import(repo):
    write(repo, "scripts/target.py", "VALUE = 1\n")
    write(
        repo,
        "scripts/source.py",
        "import subprocess\nsubprocess.run(['python', '-m', 'scripts.target'], check=True)\n",
    )
    assert Audit(repo).run() == []


HISTORY_FEATURE = "../features/repository/formal-history.feature"


@scenario(HISTORY_FEATURE, "Reject editing a recorded result index")
def test_bdd_reject_history_edit():
    pass


@scenario(HISTORY_FEATURE, "Reject removing a recorded result index")
def test_bdd_reject_history_removal():
    pass


@scenario(HISTORY_FEATURE, "Register a correction with a new execution identity")
def test_bdd_register_correction():
    pass


@scenario(HISTORY_FEATURE, "Reject removing an apparently unused Snapshot")
def test_bdd_reject_unapproved_removal():
    pass


@scenario(HISTORY_FEATURE, "Reject removing a Snapshot used by a formal result")
def test_bdd_reject_referenced_removal():
    pass


@scenario(HISTORY_FEATURE, "Accept a compact Result record with its canonical hash")
def test_bdd_accept_v2_result():
    pass


@scenario(HISTORY_FEATURE, "Reject a compact Result record with a mismatched hash")
def test_bdd_reject_v2_result_hash():
    pass


@scenario(HISTORY_FEATURE, "Record verified outputs as discarded and unavailable")
def test_bdd_record_discarded_outputs():
    pass


@scenario(HISTORY_FEATURE, "Reject a discarded output marked retrievable")
def test_bdd_reject_retrievable_discarded_output():
    pass


@given("a recorded formal result", target_fixture="recorded_result")
def recorded_result(history):
    repo, base, snapshot = history
    path = "outputs/index/run.yaml"
    dump(repo, path, result_record(base))
    recorded = commit_tree(repo)
    return repo, base, recorded, path, snapshot, (repo / path).read_bytes()


@given(
    "a valid version 2 formal Result record with synthetic research conclusions",
    target_fixture="version_2_result",
)
def given_version_2_result(history):
    repo, base, _ = history
    path = "outputs/index/run-v2.yaml"
    record = version_2_result_record(base)
    dump(repo, path, record)
    stage_tree(repo)
    return {"repo": repo, "base": base, "path": path, "record": record}


@when("the formal Result index is audited", target_fixture="version_2_errors")
def audit_version_2_result(version_2_result):
    return Audit(version_2_result["repo"]).run(version_2_result["base"])


@then("the record passes its canonical saved-result hash check")
def accept_version_2_result(version_2_result, version_2_errors):
    assert version_2_errors == []
    record = version_2_result["record"]
    expected = hashlib.sha256(
        json.dumps(
            record["result_record"],
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert record["sha256"] == expected


@when("its canonical saved-result hash is changed")
def change_version_2_result_hash(version_2_result):
    record = version_2_result["record"]
    record["sha256"] = "0" * 64
    dump(version_2_result["repo"], version_2_result["path"], record)
    stage_tree(version_2_result["repo"])


@then("the formal Result index fails validation")
def reject_version_2_result(version_2_result):
    errors = Audit(version_2_result["repo"]).run(version_2_result["base"])
    assert any("result_record canonical sha256 mismatch" in error for error in errors)


@then("the index rejects a discarded output marked retrievable")
def reject_retrievable_discarded_output(version_2_result):
    errors = Audit(version_2_result["repo"]).run(version_2_result["base"])
    assert any("discarded output cannot be retrievable" in error for error in errors)


@when("every source output is recorded as discarded after required gates")
def mark_version_2_outputs_discarded(version_2_result):
    members = version_2_result["record"]["execution_evidence"]["output_files"]
    for item in members:
        item.update(
            integrity_verified=True,
            disposition="discarded_after_required_gates",
            retrievable=False,
        )
    dump(version_2_result["repo"], version_2_result["path"], version_2_result["record"])
    stage_tree(version_2_result["repo"])


@then("the index identifies each source hash and marks it not retrievable")
def verify_version_2_discarded_outputs(version_2_result):
    assert Audit(version_2_result["repo"]).run(version_2_result["base"]) == []
    for item in version_2_result["record"]["execution_evidence"]["output_files"]:
        assert len(item["sha256"]) == 64
        assert item["disposition"] == "discarded_after_required_gates"
        assert item["retrievable"] is False


@when("a discarded source output is marked retrievable")
def mark_discarded_output_retrievable(version_2_result):
    version_2_result["record"]["execution_evidence"]["output_files"][0][
        "retrievable"
    ] = True
    dump(version_2_result["repo"], version_2_result["path"], version_2_result["record"])
    stage_tree(version_2_result["repo"])


@when("the recorded index is edited")
def edit_recorded_index(recorded_result):
    repo, _, _, path, _, original = recorded_result
    (repo / path).write_bytes(b"# edited\n" + original)
    stage_tree(repo)


@then("the historical edit is rejected")
def reject_recorded_edit(recorded_result):
    repo, _, recorded, _, _, _ = recorded_result
    assert any("result index is immutable" in e for e in Audit(repo).run(recorded))


@when("the recorded index is removed")
def remove_recorded_index(recorded_result):
    repo, _, _, path, _, _ = recorded_result
    (repo / path).unlink()
    stage_tree(repo)


@then("the historical removal is rejected")
def reject_recorded_removal(recorded_result):
    repo, _, recorded, _, _, _ = recorded_result
    assert any("result index removal" in e for e in Audit(repo).run(recorded))


@when("a correction uses a new execution ID")
def register_correction(recorded_result):
    repo, base, _, _, _, _ = recorded_result
    correction = result_record(base, "run-2")
    correction["sha256"] = "c" * 64
    dump(repo, "outputs/index/run-2.yaml", correction)
    stage_tree(repo)


@then("the correction is accepted and the recorded index remains unchanged")
def accept_correction(recorded_result):
    repo, _, recorded, path, _, original = recorded_result
    assert Audit(repo).run(recorded) == []
    assert (repo / path).read_bytes() == original
    assert (repo / "outputs/index/run-2.yaml").is_file()


@given("a registered Snapshot without a recorded result", target_fixture="removal_case")
def unused_snapshot(history):
    return history


@given(
    "a registered Snapshot referenced by a formal result", target_fixture="removal_case"
)
def referenced_snapshot(recorded_result):
    repo, _, recorded, _, snapshot, _ = recorded_result
    return repo, recorded, snapshot


@when("removal is requested without authorization", target_fixture="removal_errors")
def request_unapproved_removal(removal_case):
    repo, base, path = removal_case
    (repo / path).unlink()
    stage_tree(repo)
    return Audit(repo).run(base)


@when("removal is requested with an exception", target_fixture="removal_errors")
def request_referenced_removal(removal_case):
    repo, base, path = removal_case
    (repo / path).unlink()
    stage_tree(repo)
    return Audit(repo).run(base, [path], "Requested fixture removal")


@then("the unauthorized removal is rejected")
def reject_unapproved_removal(removal_errors):
    assert any("explicit approval" in e for e in removal_errors)


@then("the referenced removal is rejected")
def reject_referenced_removal(removal_errors):
    assert any("referenced Snapshot removal" in e for e in removal_errors)
