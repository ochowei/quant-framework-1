"""Import externally reviewed evidence, bound to an exact clean candidate.

The caller's independently supplied digest is the trust boundary. This module
checks integrity and references, not reviewer identity or semantic sufficiency.
"""

import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath

SHA256 = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
NON_TEST_METHODS = {"manual-review", "static-audit", "data-validation", "reproduction"}
STATUSES = {"PASS", "FAIL", "BLOCKED", "NOT_RUN", "UNVERIFIED", "NOT_APPLICABLE"}
APPLICABILITY_FIELDS = {"applicability_scope", "applicability_reason"}
TEXT_FIELDS = (
    "requirement",
    "spec_path",
    "method",
    "criterion",
    "status",
    "executed_commit",
    "verification_id",
    "procedure",
    "environment",
    "observed_result",
    "limitations",
    "verifier",
    "reviewer",
    "review_basis",
)


def git(root, *args):
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise ValueError("cannot resolve evidence Git version")
    return result.stdout.strip()


def subject_commit(root):
    """Never apply exact-commit evidence to a changed candidate worktree."""
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("evidence requires repository root")
    commit = git(root, "rev-parse", "HEAD")
    if not COMMIT.fullmatch(commit):
        raise ValueError("evidence requires full subject commit")
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("evidence requires a clean candidate")
    return commit


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member in evidence")
        result[key] = value
    return result


def digest(data):
    return hashlib.sha256(data).hexdigest()


def criterion_key(criterion):
    return (
        criterion["id"],
        criterion["path"],
        criterion["method"],
        criterion["description"],
    )


def checked_file(bundle, name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("unsafe evidence path")
    rel = PurePosixPath(name)
    if rel.is_absolute() or ".." in rel.parts or rel.as_posix() != name:
        raise ValueError("unsafe evidence path")
    path = bundle
    for part in rel.parts:
        path /= part
        if path.is_symlink():
            raise ValueError("unsafe evidence path")
    if not path.is_file() or not path.resolve().is_relative_to(bundle):
        raise ValueError("missing or invalid evidence artifact")
    content = path.read_bytes()
    if not content:
        raise ValueError("empty evidence artifact")
    return digest(content)


def load_reviewed_evidence(root, path, pin, criteria, initial_commit):
    """Return an all-or-nothing map keyed by the exact declared criterion."""
    if not isinstance(pin, str) or not SHA256.fullmatch(pin):
        raise ValueError("independently supplied reviewed evidence SHA-256 required")
    commit = subject_commit(root)
    if commit != initial_commit:
        raise ValueError("subject commit changed during verification")
    path = Path(path).absolute()
    if path.resolve().is_relative_to(root) or path.resolve() != path:
        raise ValueError("evidence manifest must be external and not a symlink")
    if not path.is_file():
        raise ValueError("missing evidence manifest")
    raw = path.read_bytes()
    if digest(raw) != pin:
        raise ValueError("manifest SHA-256 mismatch")
    manifest = json.loads(raw, object_pairs_hook=strict_object)
    if not isinstance(manifest, dict) or set(manifest) != {
        "schema_version",
        "subject_commit",
        "records",
    }:
        raise ValueError("invalid evidence manifest fields")
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise ValueError("unsupported evidence schema")
    if manifest["subject_commit"] != commit:
        raise ValueError("subject commit mismatch")
    records = manifest["records"]
    if not isinstance(records, list) or not records:
        raise ValueError("evidence records must be a nonempty list")
    declared = [
        criterion_key(criterion)
        for entries in criteria.values()
        for criterion in entries
        if criterion["method"] in NON_TEST_METHODS
    ]
    found = {}
    verified_files = {}
    commits = set()
    for row in records:
        if not isinstance(row, dict) or "status" not in row:
            raise ValueError("invalid evidence record fields")
        fields = {*TEXT_FIELDS, "files"}
        if row.get("status") == "NOT_APPLICABLE":
            if not APPLICABILITY_FIELDS <= row.keys():
                raise ValueError(
                    "unsupported evidence status without reviewed applicability"
                )
            fields |= APPLICABILITY_FIELDS
        if set(row) != fields:
            raise ValueError("invalid evidence record fields")
        for field in TEXT_FIELDS:
            if not isinstance(row[field], str) or not row[field].strip():
                raise ValueError(f"invalid evidence field: {field}")
        key = (row["requirement"], row["spec_path"], row["method"], row["criterion"])
        if declared.count(key) != 1:
            raise ValueError("unknown criterion or ambiguous criterion identity")
        if key in found:
            raise ValueError("duplicate evidence for criterion")
        if row["status"] not in STATUSES:
            raise ValueError("unsupported evidence status")
        if row["reviewer"].strip().casefold() == row["verifier"].strip().casefold():
            raise ValueError("independent reviewer required")
        executed = row["executed_commit"]
        if row["status"] == "NOT_APPLICABLE":
            if row["applicability_scope"] != "repository-candidate":
                raise ValueError(
                    "applicability must cover the repository candidate, not a pilot"
                )
            reason = row["applicability_reason"]
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("applicability reason required")
            if executed != commit:
                raise ValueError(
                    "applicability review requires the exact subject commit"
                )
        if executed not in commits:
            if not COMMIT.fullmatch(executed):
                raise ValueError("invalid executed commit")
            result = subprocess.run(
                ["git", "merge-base", "--is-ancestor", executed, commit],
                cwd=root,
                capture_output=True,
                check=False,
            )
            if result.returncode:
                raise ValueError("executed commit is not a reachable ancestor")
            commits.add(executed)
        files = row["files"]
        if not isinstance(files, list) or not files:
            raise ValueError("evidence artifact list required")
        names = set()
        for file in files:
            if not isinstance(file, dict) or set(file) != {"path", "sha256"}:
                raise ValueError("invalid evidence artifact fields")
            name, expected = file["path"], file["sha256"]
            if not isinstance(name, str) or name in names:
                raise ValueError("duplicate or invalid evidence artifact path")
            names.add(name)
            if not isinstance(expected, str) or not SHA256.fullmatch(expected):
                raise ValueError("invalid artifact SHA-256")
            if name not in verified_files:
                verified_files[name] = checked_file(path.parent, name)
            if verified_files[name] != expected:
                raise ValueError("artifact SHA-256 mismatch")
        found[key] = row
    return found
