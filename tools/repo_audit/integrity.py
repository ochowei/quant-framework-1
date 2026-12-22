"""Read-only provenance and historical evidence checks."""

import hashlib
import json
import re
import subprocess
from pathlib import PurePosixPath

import yaml

COMMIT = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-fA-F]{64}")
DATASET_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")
SNAPSHOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
SUPPORT = {"README.md", "AGENTS.md"}


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def safe_path(value):
    if not nonempty(value) or "\\" in value or ":" in value:
        return False
    if any(ord(char) < 32 for char in value):
        return False
    return all(part not in {"", ".", ".."} for part in value.split("/"))


def snapshot_path(item):
    if not isinstance(item, dict):
        return None
    ident, snapshot = item.get("id"), item.get("snapshot")
    if not matches(DATASET_ID, ident) or not matches(SNAPSHOT_ID, snapshot):
        return None
    return f"datasets/{ident}/snapshots/{snapshot}.yaml"


def snapshot_candidate(path):
    parts = PurePosixPath(path).parts
    return (
        len(parts) == 4
        and parts[0] == "datasets"
        and parts[2] == "snapshots"
        and parts[3].endswith(".yaml")
    )


def result_candidate(path):
    return path.startswith("outputs/index/") and path not in {
        f"outputs/index/{name}" for name in SUPPORT
    }


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=True,
    ).stdout


class Integrity:
    def __init__(self, audit, loader):
        self.audit = audit
        self.root = audit.root
        self.loader = loader
        self.current = {}
        self.trees = {}

    def error(self, path, message):
        self.audit.error(self.root / path, message)

    def review(self, path, message):
        self.audit.reviews.append(f"{path}: {message}")

    def tree(self, commit, path):
        if not matches(COMMIT, commit):
            self.error(path, "git_commit/base must be a full Git commit SHA")
            return None
        if commit not in self.trees:
            try:
                if not (self.root / ".git").exists():
                    raise ValueError("Git root required")
                actual = git(self.root, "rev-parse", "--verify", commit + "^{commit}")
                if actual.decode().strip() != commit:
                    raise ValueError("not an exact commit")
                git(self.root, "merge-base", "--is-ancestor", commit, "HEAD")
                raw = git(self.root, "ls-tree", "-r", "-t", "-z", commit)
                entries = {}
                for entry in raw.split(b"\0"):
                    if entry:
                        meta, name = entry.split(b"\t", 1)
                        mode, kind, oid = meta.decode().split()
                        entries[name.decode("utf-8")] = (mode, kind, oid)
                self.trees[commit] = entries
            except (OSError, subprocess.CalledProcessError, ValueError):
                self.trees[commit] = None
        tree = self.trees[commit]
        if tree is None:
            self.error(
                path,
                "historical commit unavailable or not reachable from HEAD; NOT VERIFIED",
            )
        return tree

    def load_blob(self, tree, path, report_at):
        entry = tree.get(path)
        if not entry or entry[0] not in {"100644", "100755"}:
            self.error(report_at, "historical regular metadata file missing")
            return None
        try:
            raw = git(self.root, "cat-file", "blob", entry[2])
            value = yaml.load(raw, Loader=self.loader)
        except (OSError, subprocess.CalledProcessError, yaml.YAMLError, ValueError):
            self.error(report_at, "historical YAML unreadable or invalid")
            return None
        if not isinstance(value, dict):
            self.error(report_at, "historical metadata must be a mapping")
            return None
        return value

    def historical_asset(self, tree, asset, report_at):
        if not safe_path(asset):
            self.error(report_at, "asset must be a safe repository-relative path")
            return
        parts = PurePosixPath(asset).parts
        entry = tree.get(asset)
        if (
            len(parts) < 2
            or parts[0] not in {"scripts", "frameworks", "libs"}
            or not entry
            or entry[0] not in {"100644", "100755", "040000"}
        ):
            self.error(report_at, "historical asset missing or invalid")
            return
        if parts[0] == "scripts" and (
            len(parts) != 2
            or not asset.endswith(".py")
            or parts[-1] == "__init__.py"
            or entry[1] != "blob"
        ):
            self.error(report_at, "historical Script must be a Python file")
        if parts[0] == "libs" and (
            len(parts) != 2
            or (entry[1] == "blob" and not asset.endswith(".py"))
            or parts[-1] == "__init__.py"
            or (entry[1] == "tree" and f"{asset}/__init__.py" not in tree)
        ):
            self.error(report_at, "historical Lib must be a module or package")
        if parts[0] == "frameworks" and (
            f"frameworks/{parts[1]}/framework.yaml" not in tree
        ):
            self.error(report_at, "historical Framework definition missing")

    def historical_snapshot(self, commit, item, report_at):
        path = snapshot_path(item)
        if path is None:
            self.error(report_at, "invalid Dataset/Snapshot reference")
            return
        tree = self.tree(commit, report_at)
        if tree is None:
            return
        data = self.load_blob(tree, path, report_at)
        definition = self.load_blob(
            tree, f"datasets/{item['id']}/dataset.yaml", report_at
        )
        if data is not None and (
            data.get("id") != item["snapshot"] or not matches(HASH, data.get("sha256"))
        ):
            self.error(report_at, "historical Snapshot identity or hash invalid")
        if definition is not None and definition.get("id") != item["id"]:
            self.error(report_at, "historical Dataset identity invalid")

    def members(self, path, data):
        scope = data.get("hash_scope", "content")
        if scope not in ("content", "manifest"):
            self.error(path, "invalid hash_scope")
        if "members" not in data:
            if scope == "manifest":
                self.error(path, "manifest hash_scope requires members")
            return
        members = data["members"]
        if not isinstance(members, list) or not members:
            self.error(path, "members must be a nonempty list")
            return
        seen = set()
        canonical = []
        for item in members:
            if not isinstance(item, dict) or not safe_path(item.get("path")):
                self.error(path, "invalid member path")
                continue
            name = item["path"]
            if name in seen:
                self.error(path, "duplicate member path")
            seen.add(name)
            if not matches(HASH, item.get("sha256")):
                self.error(path, "invalid member SHA-256")
            else:
                canonical.append({"path": name, "sha256": item["sha256"].lower()})
        if scope == "manifest" and len(canonical) == len(members):
            raw = json.dumps(
                sorted(canonical, key=lambda item: item["path"]),
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            if hashlib.sha256(raw).hexdigest() != str(data.get("sha256")).lower():
                self.error(path, "canonical manifest sha256 mismatch")

    def lineage(self, path, data):
        if "lineage" not in data:
            return
        lineage = data["lineage"]
        if not isinstance(lineage, dict):
            self.error(path, "lineage must be a mapping")
            return
        commit = lineage.get("git_commit")
        self.tree(commit, path)
        if not isinstance(lineage.get("parameters"), dict):
            self.error(path, "lineage.parameters must be a mapping")
        if not nonempty(lineage.get("transformation")):
            self.error(path, "lineage.transformation must be nonempty")
        upstream = lineage.get("upstream")
        if not isinstance(upstream, list) or not upstream:
            self.error(path, "lineage.upstream must be a nonempty list")
            return
        seen = set()
        for item in upstream:
            target = snapshot_path(item)
            if target is None:
                self.error(path, "invalid upstream Snapshot reference")
                continue
            if target == path or target in seen:
                self.error(path, "self or duplicate upstream Snapshot reference")
            seen.add(target)
            self.historical_snapshot(item.get("git_commit", commit), item, path)

    def result(self, path, data, executions):
        for key in ("asset", "git_commit", "execution_id", "command", "sha256"):
            if not nonempty(data.get(key)):
                self.error(path, f"{key} must be a nonempty string")
        ident = data.get("execution_id")
        if nonempty(ident):
            if ident in executions:
                self.error(path, "duplicate execution_id")
            executions.add(ident)
        if not matches(HASH, data.get("sha256")):
            self.error(path, "result sha256 must be 64 hex digits")
        tree = self.tree(data.get("git_commit"), path)
        if tree is not None:
            self.historical_asset(tree, data.get("asset"), path)
        datasets = data.get("datasets")
        if not isinstance(datasets, list):
            self.error(path, "datasets must be a list (empty is allowed)")
            return
        seen = set()
        for item in datasets:
            target = snapshot_path(item)
            if target is not None and target in seen:
                self.error(path, "duplicate result Snapshot reference")
            seen.add(target)
            self.historical_snapshot(data.get("git_commit"), item, path)

        self.result_v2(path, data)

    def result_v2(self, path, data):
        version = data.get("schema_version")
        if version is None or version == 1:
            return
        if type(version) is not int or version != 2:
            self.error(path, "unsupported formal Result schema_version")
            return

        if data.get("sha256_scope") != "result_record_canonical_json_v1":
            self.error(path, "invalid result_record sha256_scope")
        result_record = data.get("result_record")
        if not isinstance(result_record, dict) or not result_record:
            self.error(path, "result_record must be a nonempty mapping")
        else:
            if (
                not isinstance(result_record.get("summary"), dict)
                or not result_record["summary"]
            ):
                self.error(path, "result_record.summary must be a nonempty mapping")
            hypotheses = result_record.get("hypothesis_results")
            if (
                not isinstance(hypotheses, list)
                or not hypotheses
                or any(
                    not isinstance(item, dict)
                    or not nonempty(item.get("id"))
                    or not nonempty(item.get("status"))
                    for item in hypotheses
                )
            ):
                self.error(
                    path,
                    "result_record.hypothesis_results must record IDs and statuses",
                )
            candidates = result_record.get("candidate_records")
            if not isinstance(candidates, list) or not candidates:
                self.error(path, "result_record.candidate_records must be nonempty")
            else:
                for item in candidates:
                    if (
                        not isinstance(item, dict)
                        or not nonempty(item.get("candidate_id"))
                        or not isinstance(item.get("configuration"), dict)
                        or item.get("status")
                        not in {"completed", "failed", "uncompleted", "not_run"}
                    ):
                        self.error(path, "invalid result_record candidate/status entry")
            if (
                not isinstance(result_record.get("execution_conditions"), dict)
                or not result_record["execution_conditions"]
            ):
                self.error(
                    path,
                    "result_record.execution_conditions must be a nonempty mapping",
                )
            if (
                not isinstance(result_record.get("independent_reproduction"), dict)
                or not result_record["independent_reproduction"]
            ):
                self.error(
                    path,
                    "result_record.independent_reproduction must be a nonempty mapping",
                )
            try:
                canonical = json.dumps(
                    result_record,
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode("utf-8")
            except (TypeError, ValueError):
                self.error(path, "result_record is not canonical JSON data")
            else:
                if (
                    hashlib.sha256(canonical).hexdigest()
                    != str(data.get("sha256")).lower()
                ):
                    self.error(path, "result_record canonical sha256 mismatch")

        execution = data.get("execution_evidence")
        if not isinstance(execution, dict):
            self.error(path, "execution_evidence must be a mapping")
            return
        if not matches(HASH, execution.get("manifest_sha256")):
            self.error(path, "execution_evidence.manifest_sha256 must be a SHA-256")
        members = execution.get("output_files")
        if not isinstance(members, list) or not members:
            self.error(path, "execution_evidence.output_files must be nonempty")
            return
        seen = set()
        for item in members:
            if not isinstance(item, dict) or not safe_path(item.get("path")):
                self.error(path, "invalid execution output member path")
                continue
            member_path = item["path"]
            if member_path in seen:
                self.error(path, "duplicate execution output member path")
            seen.add(member_path)
            if not matches(HASH, item.get("sha256")):
                self.error(path, "invalid execution output member SHA-256")
            if item.get("integrity_verified") is not True:
                self.error(path, "execution output member integrity was not verified")
            disposition = item.get("disposition")
            retrievable = item.get("retrievable")
            if disposition == "discarded_after_required_gates":
                if retrievable is not False:
                    self.error(path, "discarded output cannot be retrievable")
            elif disposition == "retained":
                if (
                    retrievable is not True
                    or item.get("retrieval_verified") is not True
                ):
                    self.error(
                        path, "retained output requires verified authorized retrieval"
                    )
            else:
                self.error(path, "invalid execution output disposition")

    def static(self):
        executions = set()
        for rel in sorted(self.audit.paths):
            path = rel.as_posix()
            if not (self.root / rel).is_file():
                continue
            if snapshot_candidate(path) or result_candidate(path):
                if result_candidate(path) and (
                    len(rel.parts) != 3 or rel.suffix != ".yaml"
                ):
                    self.error(path, "expected a flat formal result YAML index")
                    continue
                data = self.audit.load(self.root / rel)
                self.current[path] = data
                if snapshot_candidate(path):
                    if not matches(SNAPSHOT_ID, rel.stem):
                        self.error(path, "invalid Snapshot ID")
                    self.members(path, data)
                    self.lineage(path, data)
                else:
                    self.result(path, data, executions)

    def references(self, records):
        targets = set()
        for path, data in records.items():
            if result_candidate(path):
                items = data.get("datasets")
            else:
                lineage = data.get("lineage")
                items = lineage.get("upstream") if isinstance(lineage, dict) else []
            if isinstance(items, list):
                targets.update(
                    target
                    for item in items
                    if (target := snapshot_path(item)) is not None
                )
        return targets

    def change(self, base, allowed_removals=(), removal_reason=None):
        tree = self.tree(base, "outputs/index")
        if tree is None:
            return
        before = {}
        for path, entry in tree.items():
            if entry[1] == "tree":
                continue
            if snapshot_candidate(path) or result_candidate(path):
                data = self.load_blob(tree, path, path)
                if data is not None:
                    before[path] = data
        referenced = self.references(before) | self.references(self.current)
        allowed = set(allowed_removals)
        if allowed and not nonempty(removal_reason):
            self.error("outputs/index", "snapshot removal requires review reason")
        for path in sorted(allowed):
            if not snapshot_candidate(path) or path not in before:
                self.error("outputs/index", "invalid snapshot removal exception")
            elif path in self.current:
                self.error(path, "unused snapshot removal exception")
        protected = {
            "id",
            "dataset_version",
            "source_id",
            "acquired_at",
            "coverage",
            "sha256",
            "members",
            "hash_scope",
            "lineage",
        }
        for path, previous in before.items():
            current = self.current.get(path)
            if current is None:
                if result_candidate(path):
                    self.error(path, "formal result index removal is forbidden")
                elif path in referenced:
                    self.error(path, "referenced Snapshot removal is forbidden")
                elif path not in allowed or not nonempty(removal_reason):
                    self.error(path, "Snapshot removal requires explicit approval")
                else:
                    self.review(
                        path, "approved removal requested; verify authorization"
                    )
                continue
            if result_candidate(path):
                try:
                    old_bytes = git(self.root, "cat-file", "blob", tree[path][2])
                    new_bytes = (self.root / path).read_bytes()
                except (OSError, subprocess.CalledProcessError):
                    self.error(path, "formal result comparison unavailable")
                else:
                    if old_bytes != new_bytes:
                        self.error(path, "formal result index is immutable")
                continue
            if any(
                (key in previous, previous.get(key))
                != (key in current, current.get(key))
                for key in protected
            ):
                self.error(path, "Snapshot identity/content/lineage is immutable")
            for key in (set(previous) | set(current)) - protected:
                if previous.get(key) == current.get(key):
                    continue
                if key in {"validation", "validation_evidence"}:
                    evidence = current.get("validation_evidence")
                    if evidence == previous.get("validation_evidence"):
                        evidence = None
                else:
                    evidence = current.get("change_reason")
                    if evidence == previous.get("change_reason"):
                        evidence = None
                if not nonempty(evidence):
                    self.error(path, "metadata change needs evidence or reason")
                else:
                    self.review(path, "verify metadata correction evidence")
