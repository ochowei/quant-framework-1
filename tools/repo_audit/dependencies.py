"""Conservative AST-based checks of dependencies between registered assets."""

import ast
from pathlib import PurePosixPath


def owner(path):
    parts = PurePosixPath(path).parts
    if len(parts) < 2:
        return None
    kind, name = parts[:2]
    if kind not in {"libs", "scripts", "frameworks"}:
        return None
    if name == "__init__.py":
        return None
    if kind in {"libs", "scripts"} and name.endswith(".py"):
        name = name[:-3]
    return kind, name


def module_name(path):
    parts = list(PurePosixPath(path).parts)
    if len(parts) >= 4 and parts[0] == "frameworks" and parts[2] == "src":
        parts = parts[3:]
    if parts[-1] == "__init__.py":
        parts.pop()
    else:
        parts[-1] = parts[-1][:-3]
    return ".".join(parts)


def imports(node, package):
    if isinstance(node, ast.Import):
        return [item.name for item in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level:
        parts = package.split(".") if package else []
        if node.level > len(parts):
            return []
        prefix = parts[: len(parts) - node.level + 1]
        if node.module:
            prefix.extend(node.module.split("."))
        base = ".".join(prefix)
    else:
        base = node.module or ""
    names = [base] if base else []
    names.extend(f"{base}.{item.name}" for item in node.names if base)
    return names


def audit_dependencies(audit):
    modules = {}
    files = []
    for rel in sorted(audit.paths):
        path = rel.as_posix()
        source = owner(path)
        if source is None or rel.suffix != ".py":
            continue
        if not (audit.root / rel).is_file():
            continue
        parts = rel.parts
        if source[0] == "frameworks" and len(parts) >= 4 and parts[2] == "src":
            name = module_name(path)
        elif source[0] == "frameworks":
            # Tests can import other frameworks, but are not installed modules.
            name = ""
        else:
            name = module_name(path)
        files.append((rel, source, name))
        if name:
            modules.setdefault(name, set()).add(source)
            if source[0] == "frameworks":
                prefix = f"frameworks.{source[1]}.src."
                modules.setdefault(prefix + name, set()).add(source)
        modules.setdefault(".".join(source), set()).add(source)

    def resolve(name):
        parts = name.split(".")
        while parts:
            candidates = modules.get(".".join(parts))
            if candidates:
                return candidates
            parts.pop()
        return set()

    edges = {}
    for rel, source, name in files:
        try:
            tree = ast.parse((audit.root / rel).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, SyntaxError):
            audit.error(audit.root / rel, "dependency AST unavailable")
            continue
        package = name if rel.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(tree):
            targets = set()
            for imported in imports(node, package):
                candidates = resolve(imported)
                if len(candidates) > 1:
                    audit.reviews.append(
                        f"{rel}: ambiguous internal import at line {node.lineno}"
                    )
                    continue
                if not candidates:
                    continue
                target = next(iter(candidates))
                if source == target or target in targets:
                    continue
                targets.add(target)
                if source[0] == "libs" and target[0] in {"scripts", "frameworks"}:
                    audit.error(
                        audit.root / rel,
                        f"forbidden Lib dependency on {'.'.join(target)} "
                        f"at line {node.lineno}",
                    )
                if source[0] == target[0] == "frameworks":
                    audit.error(
                        audit.root / rel,
                        f"direct cross-Framework dependency on {'.'.join(target)} "
                        f"at line {node.lineno}",
                    )
                if source[0] in {"frameworks", "scripts"} and target[0] == "scripts":
                    label = "Framework" if source[0] == "frameworks" else "Script"
                    audit.error(
                        audit.root / rel,
                        f"forbidden {label} dependency on {'.'.join(target)} "
                        f"at line {node.lineno}",
                    )
                edges.setdefault(source, {})[target] = (rel, node.lineno)

    # A back edge yields a concrete cycle with a source path and line per edge.
    visited = set()
    active = []
    reported = set()

    def visit(node):
        if node in visited:
            return
        active.append(node)
        for target, (path, line) in sorted(edges.get(node, {}).items()):
            if target in active:
                cycle = active[active.index(target) :] + [target]
                key = frozenset(cycle)
                if key in reported:
                    continue
                reported.add(key)
                chain = " -> ".join(".".join(item) for item in cycle)
                label = "Lib" if all(item[0] == "libs" for item in cycle) else "Asset"
                audit.error(
                    audit.root / path,
                    f"{label} dependency cycle: {chain} (line {line})",
                )
            else:
                visit(target)
        active.pop()
        visited.add(node)

    for node in sorted(edges):
        visit(node)
