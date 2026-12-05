"""Read-only structural and metadata audit for quant-framework-1."""

import argparse
import ast
import re
from datetime import date, datetime
from pathlib import Path

import yaml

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
)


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

    def error(self, path, message):
        self.errors.append(f"{path.relative_to(self.root)}: {message}")

    def load(self, path):
        try:
            value = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            self.error(path, f"cannot read YAML: {exc}")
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
                self.error(path, f"invalid relation for {ident}: {rel!r}")
                continue
            pair = (ident, rel)
            if pair in result:
                self.error(path, f"duplicate relationship: {pair}")
            result.add(pair)
        return result

    def required_file(self, path):
        if not path.is_file() or path.is_symlink():
            self.error(path, "required regular file is missing")

    def required_dir(self, path):
        if not path.is_dir() or path.is_symlink():
            self.error(path, "required directory is missing")

    def python(self, path):
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeError, SyntaxError) as exc:
            self.error(path, f"invalid Python source: {exc}")

    def assets(self, kind):
        base = self.root / f"{kind}s"
        self.required_dir(base)
        result = {}
        for folder in children(base):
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
                            self.error(path, f"duplicate source id: {ident}")
                        sources.add(ident)
                if not sources:
                    self.error(path, "at least one source is required")
                result[folder.name] = self.links(
                    path, data.get("frameworks"), RELATIONS.values()
                )
                snapshots = folder / "snapshots"
                if snapshots.exists():
                    self.required_dir(snapshots)
                for snap in children(snapshots):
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
        for key in ("start", "end"):
            value = coverage.get(key)
            try:
                if not isinstance(value, date):
                    datetime.fromisoformat(value)
            except (TypeError, ValueError):
                self.error(path, f"coverage.{key} must be an ISO date or timestamp")
        storage = self.mapping(path, data.get("storage"), "storage")
        self.fields(path, storage, ("provider", "locator"))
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
        for path in children(base):
            if path.is_file() and path.name in SUPPORT:
                continue
            if path.is_file() and path.suffix == ".py" and not path.is_symlink():
                self.python(path)
                if path.name != "__init__.py":
                    targets.add(path.name)
            elif kind == "libs" and path.is_dir() and not path.is_symlink():
                self.required_file(path / "__init__.py")
                targets.add(path.name)
                for module in path.rglob("*.py"):
                    if not any(
                        part.startswith(".") for part in module.relative_to(path).parts
                    ):
                        self.python(module)
            else:
                self.error(path, f"unexpected entry in {kind}")
        index = base / "references.yaml"
        for key, value in self.load(index).items():
            if not isinstance(key, str) or key not in targets:
                self.error(index, f"unknown or invalid asset path: {key!r}")
            self.refs(index, value)

    def skills(self):
        for name in SKILLS:
            path = self.root / ".agents" / "skills" / name / "SKILL.md"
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
            except (OSError, UnicodeError, ValueError, yaml.YAMLError) as exc:
                self.error(path, f"invalid skill: {exc}")

    def run(self):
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
        return self.errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    args = parser.parse_args()
    errors = Audit(args.root.resolve()).run()
    if errors:
        for error in errors:
            print(error)
        print(f"Repository audit failed: {len(errors)} violation(s).")
        return 1
    print("Repository audit passed (structural and metadata checks only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
