"""Read-only structural and metadata audit for quant-framework-1."""

import argparse
import ast
import os
import re
import subprocess
import tomllib
from datetime import date, datetime
from pathlib import Path

import yaml

if __package__:
    from .repo_audit.dependencies import audit_dependencies
    from .repo_audit.integrity import Integrity
    from .repo_audit.specifications import audit_specification_ids
else:
    from repo_audit.dependencies import audit_dependencies
    from repo_audit.integrity import Integrity
    from repo_audit.specifications import audit_specification_ids

ID = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
HASH = re.compile(r"[0-9a-fA-F]{64}\Z")
RELATIONS = {"uses": "used-by", "produces": "produced-by", "supports": "supported-by"}
SUPPORT = {"README.md", "AGENTS.md", "references.yaml"}
SKILLS = (
    "manage-framework",
    "manage-dataset",
    "manage-lib",
    "manage-script",
    "audit-repo",
    "manage-implementation-plan",
    "manage-spec",
    "run-experiment",
)


# The candidate is the Git index's path set, with working-tree contents.
ROOT_FILES = {
    "AGENTS.md",
    "README.md",
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    ".gitignore",
    ".github/workflows/ci.yml",
    "tools/check_repo.py",
    "outputs/index/README.md",
}
ROOT_DIRS = {
    "frameworks",
    "datasets",
    "libs",
    "scripts",
    ".agents/skills",
    ".github/workflows",
    "tools",
    "tests",
    "docs",
    "outputs/index",
}
OPTIONAL_ROOT_DIRS = {"specs", "features"}
ROOT_ALLOWED = (
    {Path(p).parts[0] for p in ROOT_FILES | ROOT_DIRS}
    | OPTIONAL_ROOT_DIRS
    | {".env.example"}
)
IGNORED_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
SECRET_RULES = {
    "private key header": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "GitHub credential": re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b"
    ),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "OpenAI project key": re.compile(r"\bsk-proj-[A-Za-z0-9_-]{40,}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
}
PRIVATE_LINK = re.compile(
    r"(?:https?://(?:drive\.google\.com|docs\.google\.com|"
    r"(?:www\.)?notion\.so|app\.notion\.com|(?:www\.)?dropbox\.com)/"
    r"|obsidian://)",
    re.IGNORECASE,
)


def candidate_paths(root):
    """Use tracked paths in Git, or an explicitly supplied standalone tree."""
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "-z"],
            capture_output=True,
            check=True,
        )
        return {Path(os.fsdecode(p)) for p in result.stdout.split(b"\0") if p}
    paths = set()
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        dirs[:] = [
            name
            for name in dirs
            if name not in IGNORED_DIRS
            and not (parent.relative_to(root) == Path("outputs") and name == "local")
            and not (
                parent.relative_to(root).parts[:1] == ("datasets",)
                and name in {"raw", "cache"}
            )
        ]
        for name in [*dirs, *files]:
            paths.add((parent / name).relative_to(root))
    return paths


def forbidden_filename(path):
    name = path.name.lower()
    return (
        name == ".env"
        or (name.startswith(".env.") and name != ".env.example")
        or name.endswith((".pem", ".key"))
        or name == "credentials.json"
        or "secrets" in (part.lower() for part in path.parts[:-1])
    )


def coverage_value(value):
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError("timezone required")
        return "timestamp", value
    if isinstance(value, date):
        return "date", value
    if isinstance(value, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return "date", date.fromisoformat(value)
        if "T" not in value:
            raise ValueError("ISO timestamp required")
        return coverage_value(datetime.fromisoformat(value))
    raise ValueError("ISO date or timestamp required")


class UniqueLoader(yaml.SafeLoader):
    """Safe YAML loader rejecting ambiguous duplicate mapping keys."""


def unique_mapping(loader, node):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        try:
            duplicate = key in result
        except TypeError as exc:
            raise yaml.YAMLError("unhashable mapping key") from exc
        if duplicate:
            raise yaml.YAMLError(f"duplicate mapping key: {key!r}")
        result[key] = loader.construct_object(value_node)
    return result


UniqueLoader.add_constructor("tag:yaml.org,2002:map", unique_mapping)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def children(path):
    if not path.is_dir():
        return []
    return sorted(
        p
        for p in path.iterdir()
        if not p.name.startswith(".") and p.name != "__pycache__"
    )


class Audit:
    def __init__(self, root):
        self.root = root
        self.errors = []
        self.reviews = []
        self.paths = set()

    def layout_security(self):
        try:
            self.paths = candidate_paths(self.root)
        except (OSError, subprocess.CalledProcessError):
            self.error(self.root, "cannot enumerate candidate paths")
            return
        tracked = (self.root / ".git").exists()
        for name in sorted(ROOT_FILES):
            self.required_file(self.root / name)
            if tracked and Path(name) not in self.paths:
                self.error(self.root / name, "required file must be Git-tracked")
        for name in sorted(ROOT_DIRS):
            self.required_dir(self.root / name)
        for name in sorted(OPTIONAL_ROOT_DIRS):
            path = self.root / name
            if any(rel.parts[0] == name for rel in self.paths) and (
                not path.is_dir() or path.is_symlink()
            ):
                self.error(path, "expected directory for optional root entry")
        # Check every ancestor before opening any candidate file.
        for rel in sorted(self.paths | {Path(p) for p in ROOT_FILES | ROOT_DIRS}):
            path = self.root / rel
            if any((self.root / p).is_symlink() for p in [rel, *rel.parents]):
                self.error(path, "symlink candidate or ancestor is not permitted")
                continue
            if rel.parts[0] not in ROOT_ALLOWED:
                self.error(path, "unexpected repository root entry")
            if forbidden_filename(rel):
                self.error(path, "prohibited sensitive filename")
            if tracked and rel in self.paths and not path.is_file():
                self.error(path, "tracked regular file missing or unsupported")
            if not path.is_file():
                continue
            try:
                with path.open("rb") as handle:
                    for number, raw in enumerate(handle, 1):
                        line = raw.decode("utf-8", errors="replace")
                        for rule, pattern in SECRET_RULES.items():
                            if pattern.search(line):
                                self.error(path, f"{rule} at line {number}")
                        if PRIVATE_LINK.search(line):
                            self.reviews.append(
                                f"{rel}: possible private link at line {number}"
                            )
            except OSError:
                self.error(path, "cannot read candidate for security scan")

    def children(self, path):
        if not path.is_dir():
            return []
        return [
            item
            for item in children(path)
            if any(
                p == item.relative_to(self.root)
                or p.is_relative_to(item.relative_to(self.root))
                for p in self.paths
            )
        ]

    def selected_file(self, path):
        rel = path.relative_to(self.root)
        if (
            rel not in self.paths
            or not path.is_file()
            or any((self.root / p).is_symlink() for p in [rel, *rel.parents])
        ):
            self.error(path, "expected a selected regular file")
            return False
        return True

    def toml(self, path, label):
        if not self.selected_file(path):
            return {}
        try:
            with path.open("rb") as handle:
                return tomllib.load(handle)
        except (OSError, ValueError):
            self.error(path, f"invalid {label} TOML")
            return {}

    def framework_structure(self, folder):
        project = self.toml(folder / "pyproject.toml", "project")
        table = project.get("project")
        if not isinstance(table, dict) or not nonempty(table.get("name")):
            self.error(folder / "pyproject.toml", "missing project.name")
        lock = self.toml(folder / "uv.lock", "lock")
        if type(lock.get("version")) is not int:
            self.error(folder / "uv.lock", "missing integer lock version")
        src = folder / "src"
        packages = [
            p
            for p in self.children(src)
            if p.is_dir()
            and (p / "__init__.py").is_file()
            and (p / "__init__.py").relative_to(self.root) in self.paths
        ]
        if not packages:
            self.error(src, "expected a Python package with __init__.py")
        else:
            for package in packages:
                for rel in sorted(self.paths):
                    if rel.suffix == ".py" and rel.is_relative_to(
                        package.relative_to(self.root)
                    ):
                        self.python(self.root / rel)
        tests = folder / "tests"
        test_paths = [
            p
            for p in self.paths
            if p.is_relative_to(tests.relative_to(self.root))
            and (p.match("test_*.py") or p.match("*_test.py"))
        ]
        if not test_paths:
            self.error(tests, "expected a Python test file")
        for rel in sorted(test_paths):
            self.python(self.root / rel)

    def script_lock(self, path):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return
        blocks = [i for i, line in enumerate(lines) if line == "# /// script"]
        lock = path.with_suffix(".py.lock")
        has_lock = lock.relative_to(self.root) in self.paths
        if not blocks:
            if has_lock:
                self.error(lock, "lock requires PEP 723 script metadata")
            return
        try:
            if len(blocks) != 1:
                raise ValueError("multiple script blocks")
            start = blocks[0] + 1
            end = lines.index("# ///", start)
            content = []
            for line in lines[start:end]:
                if line == "#":
                    content.append("")
                elif line.startswith("# "):
                    content.append(line[2:])
                else:
                    raise ValueError("invalid comment")
            data = tomllib.loads("\n".join(content))
            if "dependencies" in data and (
                not isinstance(data["dependencies"], list)
                or not all(nonempty(x) for x in data["dependencies"])
            ):
                raise ValueError("invalid dependencies")
            if "requires-python" in data and not nonempty(data["requires-python"]):
                raise ValueError("invalid requires-python")
        except (ValueError, TypeError):
            self.error(path, "invalid PEP 723 metadata")
            return
        if not has_lock:
            self.error(lock, "PEP 723 script requires corresponding lock")
        elif type(self.toml(lock, "script lock").get("version")) is not int:
            self.error(lock, "missing integer lock version")

    def error(self, path, message):
        self.errors.append(f"{path.relative_to(self.root)}: {message}")

    def load(self, path):
        if not self.selected_file(path):
            return {}
        try:
            value = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            reason = (
                "duplicate mapping key"
                if "duplicate mapping key" in str(exc)
                else "invalid YAML or unreadable file"
            )
            self.error(path, reason)
            return {}
        if not isinstance(value, dict):
            self.error(path, "expected a YAML mapping")
            return {}
        return value

    def fields(self, path, data, names):
        for name in names:
            if not nonempty(data.get(name)):
                self.error(path, f"{name} must be a nonempty string")

    def mapping(self, path, value, name):
        if not isinstance(value, dict):
            self.error(path, f"{name} must be a mapping")
            return {}
        return value

    def entries(self, path, value, name):
        if not isinstance(value, list):
            self.error(path, f"{name} must be a list")
            return []
        items = []
        for item in value:
            if not isinstance(item, dict):
                self.error(path, f"{name} entries must be mappings")
            else:
                items.append(item)
        return items

    def refs(self, path, value):
        for item in self.entries(path, value, "references"):
            self.fields(path, item, ("title", "locator"))
            if item.get("type") == "obsidian":
                self.fields(path, item, ("vault",))

    def links(self, path, value, allowed):
        result = set()
        for item in self.entries(path, value, "relationships"):
            ident, rel = item.get("id"), item.get("relation")
            if not isinstance(ident, str) or not ID.fullmatch(ident):
                self.error(path, "relationship id is invalid")
                continue
            if not isinstance(rel, str) or rel not in allowed:
                self.error(path, "invalid relationship relation")
                continue
            pair = (ident, rel)
            if pair in result:
                self.error(path, "duplicate relationship")
            result.add(pair)
        return result

    def required_file(self, path):
        if not path.is_file() or path.is_symlink():
            self.error(path, "required regular file is missing")
        elif path.relative_to(self.root) not in self.paths:
            self.error(path, "required file is outside candidate paths")

    def required_dir(self, path):
        if not path.is_dir() or path.is_symlink():
            self.error(path, "required directory is missing")

    def python(self, path):
        if not self.selected_file(path):
            return
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeError, SyntaxError) as exc:
            line = getattr(exc, "lineno", None)
            self.error(path, f"invalid Python source (line {line})")

    def assets(self, kind):
        base = self.root / f"{kind}s"
        self.required_dir(base)
        result = {}
        for folder in self.children(base):
            if folder.is_file() and folder.name in SUPPORT:
                continue
            if not folder.is_dir() or folder.is_symlink():
                self.error(folder, f"expected {kind} directory")
                continue
            path = folder / f"{kind}.yaml"
            data = self.load(path)
            if not ID.fullmatch(folder.name) or data.get("id") != folder.name:
                self.error(path, "id must match the stable directory name")
            self.fields(path, data, ("description",))
            self.refs(path, data.get("references"))
            if kind == "framework":
                if "entrypoint" in data:
                    self.fields(path, data, ("entrypoint",))
                for name in ("README.md", "pyproject.toml", "uv.lock"):
                    self.required_file(folder / name)
                for name in ("src", "tests"):
                    self.required_dir(folder / name)
                self.framework_structure(folder)
                result[folder.name] = self.links(path, data.get("datasets"), RELATIONS)
            else:
                self.fields(path, data, ("version", "frequency", "timezone", "format"))
                self.dataset_semantics(path, data)
                sources = set()
                for item in self.entries(path, data.get("sources"), "sources"):
                    self.fields(path, item, ("id", "provider"))
                    ident = item.get("id")
                    if nonempty(ident):
                        if ident in sources:
                            self.error(path, "duplicate source id")
                        sources.add(ident)
                if not sources:
                    self.error(path, "at least one source is required")
                result[folder.name] = self.links(
                    path, data.get("frameworks"), RELATIONS.values()
                )
                snapshots = folder / "snapshots"
                if snapshots.exists():
                    self.required_dir(snapshots)
                for snap in self.children(snapshots):
                    if snap.name in {"README.md", "AGENTS.md"} and snap.is_file():
                        continue
                    if (
                        snap.suffix != ".yaml"
                        or not snap.is_file()
                        or snap.is_symlink()
                    ):
                        self.error(snap, "expected snapshot YAML manifest")
                    else:
                        self.snapshot(snap, sources)
        return result

    def schema_fields(self, path, fields):
        if not isinstance(fields, dict) or not fields:
            self.error(path, "schema.fields must be a nonempty mapping")
            return
        for name, description in fields.items():
            if not nonempty(name) or not nonempty(description):
                self.error(path, "schema field names and descriptions must be strings")

    def dataset_semantics(self, path, data):
        self.fields(path, data, ("price_adjustment",))
        availability = self.mapping(path, data.get("availability"), "availability")
        for key in ("timestamp", "known_at"):
            if not nonempty(availability.get(key)):
                self.error(path, f"availability.{key} must be a nonempty string")
        schema = data.get("schema")
        if schema == "not_applicable":
            return
        if not isinstance(schema, dict) or set(schema) not in ({"fields"}, {"path"}):
            self.error(path, "schema must specify fields or path, or not_applicable")
            return
        if "fields" in schema:
            self.schema_fields(path, schema["fields"])
            return
        value = schema["path"]
        if not nonempty(value):
            self.error(path, "schema.path must be a relative YAML path")
            return
        relative = Path(value)
        target = path.parent / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.suffix != ".yaml"
            or target == path
            or not target.resolve().is_relative_to(path.parent.resolve())
            or target.is_symlink()
            or target.relative_to(self.root) not in self.paths
            or not target.is_file()
        ):
            self.error(path, "schema.path must reference a local dataset YAML file")
            return
        self.schema_fields(target, self.load(target).get("fields"))

    def snapshot(self, path, sources):
        data = self.load(path)
        if data.get("id") != path.stem:
            self.error(path, "snapshot id must match filename")
        self.fields(path, data, ("dataset_version", "source_id", "sha256"))
        if not nonempty(data.get("source_id")) or data["source_id"] not in sources:
            self.error(path, "source_id is not registered in dataset.yaml")
        value = data.get("sha256")
        if not isinstance(value, str) or not HASH.fullmatch(value):
            self.error(path, "sha256 must be 64 hex digits")
        try:
            acquired = data.get("acquired_at")
            parsed = (
                acquired
                if isinstance(acquired, datetime)
                else datetime.fromisoformat(acquired)
            )
            if parsed.utcoffset() is None:
                raise ValueError("missing timezone")
        except (TypeError, ValueError):
            self.error(path, "acquired_at must be a timezone-aware ISO timestamp")
        coverage = self.mapping(path, data.get("coverage"), "coverage")
        parsed_coverage = {}
        for key in ("start", "end"):
            try:
                parsed_coverage[key] = coverage_value(coverage.get(key))
            except (TypeError, ValueError):
                self.error(
                    path, f"coverage.{key} must be an ISO date or aware timestamp"
                )
        if len(parsed_coverage) == 2:
            start_kind, start = parsed_coverage["start"]
            end_kind, end = parsed_coverage["end"]
            if start_kind != end_kind:
                self.error(path, "coverage endpoints must have matching granularity")
            elif start > end:
                self.error(path, "coverage.start must not exceed coverage.end")
        validation = self.mapping(path, data.get("validation"), "validation")
        for key in ("integrity", "point_in_time"):
            if validation.get(key) not in ("passed", "failed", "unverified"):
                self.error(
                    path, f"validation.{key} must be passed, failed or unverified"
                )

    def modules(self, kind):
        base = self.root / kind
        self.required_dir(base)
        targets = set()
        entries = sorted(
            {
                self.root / Path(*rel.parts[:2])
                for rel in self.paths
                if len(rel.parts) >= 2 and rel.parts[0] == kind
            }
        )
        for path in entries:
            if path.is_file() and path.name in SUPPORT:
                continue
            if path.is_file() and path.suffix == ".py" and not path.is_symlink():
                self.python(path)
                if kind == "scripts":
                    self.script_lock(path)
                if path.name != "__init__.py":
                    targets.add(path.name)
            elif kind == "scripts" and path.name.endswith(".py.lock"):
                script = path.with_suffix("")
                if (
                    script.relative_to(self.root) not in self.paths
                    or not script.is_file()
                ):
                    self.error(path, "orphan script lock")
            elif kind == "libs" and path.is_dir() and not path.is_symlink():
                self.required_file(path / "__init__.py")
                targets.add(path.name)
                for rel in sorted(self.paths):
                    if rel.suffix == ".py" and rel.is_relative_to(
                        path.relative_to(self.root)
                    ):
                        self.python(self.root / rel)
            else:
                self.error(path, f"unexpected entry in {kind}")
        index = base / "references.yaml"
        for key, value in self.load(index).items():
            if not isinstance(key, str) or key not in targets:
                self.error(index, "unknown or invalid asset path")
            self.refs(index, value)

    def skills(self):
        for name in SKILLS:
            path = self.root / ".agents" / "skills" / name / "SKILL.md"
            if not self.selected_file(path):
                self.error(path, "invalid skill: missing regular manifest")
                continue
            try:
                raw = path.read_text(encoding="utf-8")
                if not raw.startswith("---\n"):
                    raise ValueError("missing YAML frontmatter")
                header, body = raw[4:].split("\n---\n", 1)
                data = yaml.load(header, Loader=UniqueLoader)
                if not isinstance(data, dict) or data.get("name") != name:
                    raise ValueError("name must match skill directory")
                if not nonempty(data.get("description")) or not body.strip():
                    raise ValueError("missing description or instructions")
            except (OSError, UnicodeError, ValueError, yaml.YAMLError):
                self.error(path, "invalid skill manifest or instructions")

    def run(self, base=None, allowed_removals=(), removal_reason=None):
        self.layout_security()
        if self.errors:
            return self.errors
        frameworks = self.assets("framework")
        datasets = self.assets("dataset")
        for fw, links in frameworks.items():
            for ds, rel in sorted(links):
                if (fw, RELATIONS[rel]) not in datasets.get(ds, set()):
                    self.error(
                        self.root / "frameworks" / fw / "framework.yaml",
                        f"missing Dataset reverse link: {ds} / {RELATIONS[rel]}",
                    )
        inverse = {v: k for k, v in RELATIONS.items()}
        for ds, links in datasets.items():
            for fw, rel in sorted(links):
                if (ds, inverse[rel]) not in frameworks.get(fw, set()):
                    self.error(
                        self.root / "datasets" / ds / "dataset.yaml",
                        f"missing Framework forward link: {fw} / {inverse[rel]}",
                    )
        self.modules("libs")
        self.modules("scripts")
        self.skills()
        integrity = Integrity(self, UniqueLoader)
        integrity.static()
        if base is not None:
            integrity.change(base, allowed_removals, removal_reason)
        elif allowed_removals or removal_reason:
            self.error(self.root, "snapshot removal exception requires --base")
        audit_dependencies(self)
        audit_specification_ids(self, integrity, base)
        return self.errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--base", help="Exact Git base commit for Change Audit")
    parser.add_argument(
        "--allow-snapshot-removal",
        action="append",
        default=[],
        metavar="PATH",
        help="Explicit reviewed exception for an unreferenced Snapshot",
    )
    parser.add_argument("--removal-reason", help="Reason for approved removal")
    args = parser.parse_args()
    audit = Audit(args.root.resolve())
    errors = audit.run(args.base, args.allow_snapshot_removal, args.removal_reason)
    for review in audit.reviews:
        print(f"REVIEW: {review}")
    if errors:
        for error in errors:
            print(error)
        print(f"Repository audit failed: {len(errors)} violation(s).")
        return 1
    print("Repository static audit passed (manual review may still be required).")
    if args.base is not None:
        print("Repository Change Audit passed.")
    else:
        print("Repository Change Audit NOT RUN: no --base supplied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
