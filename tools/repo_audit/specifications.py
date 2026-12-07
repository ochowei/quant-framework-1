"""Audit canonical Markdown specification structure and stable identities."""

import re
import subprocess
from pathlib import Path

ID_PATTERN = r"[A-Z][A-Z0-9]*-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})"
REQUIREMENT_ID = re.compile(ID_PATTERN)
DEFINITION = re.compile(rf"### ({ID_PATTERN}) — \S.*")
POSSIBLE_DEFINITION = re.compile(r"###\s+[A-Za-z][A-Za-z0-9]*-\S*")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
SECTION = re.compile(r"#{1,2}(?:\s|$)")
CATEGORY = re.compile(r"Spec category: (Repository|Asset|Experiment)")
MODAL = re.compile(r"\b(?:MUST|SHOULD|MAY)\b")
MANDATORY = re.compile(r"\bMUST\b")
CRITERION = re.compile(
    rf"- ({ID_PATTERN}): Method: "
    r"(gherkin|pytest|static-audit|data-validation|reproduction|manual-review)"
    r" — (\S.*)"
)
REQUIRED_SECTIONS = ("Objective", "Scope", "Requirements", "Acceptance Criteria")


def is_specification(path):
    """Recognize shared and asset-local specification locations."""
    parts = path.parts
    if path.suffix != ".md":
        return False
    if parts[0] == "specs":
        return True
    return (
        len(parts) >= 4
        and parts[0] in {"frameworks", "datasets", "libs"}
        and parts[2] == "specs"
    )


def visible_lines(text):
    """Yield source lines outside fenced examples."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.fullmatch(line)
        if fence:
            if match:
                marker, tail = match.groups()
                if (
                    marker[0] == fence[0]
                    and len(marker) >= len(fence)
                    and not tail.strip()
                ):
                    fence = None
            continue
        if match:
            marker, tail = match.groups()
            if marker[0] == "~" or "`" not in tail:
                fence = marker
                continue
        yield number, line


def parse_specification(text):
    """Return definitions, criteria and structural diagnostics with source lines."""
    requirements = []
    criteria = []
    errors = []
    headings = []
    titles = 0
    categories = []
    section = None
    current = None
    for number, line in visible_lines(text):
        if SECTION.match(line):
            current = None
            section = line[3:] if line.startswith("## ") else None
            if line.startswith("# "):
                titles += 1
            if section is not None:
                headings.append(section)
            continue
        if section is None and line.startswith("Spec category:"):
            categories.append(line)
        if section == "Requirements" and line.startswith("### "):
            current = None
            match = DEFINITION.fullmatch(line)
            if match:
                current = {
                    "id": match.group(1),
                    "line": number,
                    "body": [],
                }
                requirements.append(current)
            elif POSSIBLE_DEFINITION.match(line):
                errors.append((number, "invalid Requirement heading"))
            continue
        if current is not None and line.strip():
            current["body"].append(line)
        if section == "Acceptance Criteria" and line.startswith("- "):
            match = CRITERION.fullmatch(line)
            if match:
                ident, method, description = match.groups()
                criteria.append(
                    {
                        "id": ident,
                        "method": method,
                        "description": description,
                        "line": number,
                    }
                )
            else:
                errors.append((number, "invalid acceptance criterion"))

    if titles != 1:
        errors.append((1, "expected one H1 specification title"))
    if len(categories) != 1 or not CATEGORY.fullmatch(categories[0]):
        errors.append((1, "invalid Spec category"))
    for section in REQUIRED_SECTIONS:
        if section not in headings:
            errors.append((1, f"missing required section: {section}"))
        elif headings.count(section) != 1:
            errors.append((1, f"duplicate required section: {section}"))
    if not requirements:
        errors.append((1, "no Requirement definitions"))
    for requirement in requirements:
        body = requirement.pop("body")
        text_body = "\n".join(body)
        retired = bool(body and body[0] == "Status: RETIRED")
        requirement["retired"] = retired
        requirement["mandatory"] = not retired and bool(MANDATORY.search(text_body))
        requirement["replacements"] = []
        if retired:
            reasons = [line for line in body[1:] if line.startswith("Reason:")]
            if not any(line[7:].strip() for line in reasons):
                errors.append((requirement["line"], "retirement requires a reason"))
            for line in body[1:]:
                if line.startswith("Replaced-by:"):
                    replacements = [part.strip() for part in line[12:].split(",")]
                    if any(
                        not REQUIREMENT_ID.fullmatch(ident) for ident in replacements
                    ):
                        errors.append((requirement["line"], "invalid replacement ID"))
                    else:
                        requirement["replacements"].extend(replacements)
        elif not MODAL.search(text_body):
            errors.append((requirement["line"], "missing normative obligation"))
    return requirements, criteria, errors


def definitions(text):
    """Yield canonical identities and source locations, including retired IDs."""
    requirements, _, _ = parse_specification(text)
    for item in requirements:
        yield item["id"], item["line"]


def audit_specification_ids(audit, integrity, base):
    """Audit the candidate set and compare identity history at an exact base."""
    found = {}
    criteria = []
    for rel in sorted(audit.paths):
        if not is_specification(rel):
            continue
        path = audit.root / rel
        if not path.is_file() and path.is_dir():
            continue
        if not audit.selected_file(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            audit.error(path, "unreadable specification")
            continue
        requirements, declared, errors = parse_specification(text)
        for line, message in errors:
            audit.error(path, f"line {line}: {message}")
        criteria.extend((rel, item) for item in declared)
        for item in requirements:
            ident = item["id"]
            location = f"{rel.as_posix()}:{item['line']}"
            if ident in found:
                audit.error(
                    path,
                    f"duplicate Requirement ID {ident}: "
                    f"{found[ident]['location']} and {location}",
                )
            else:
                found[ident] = {**item, "location": location, "path": rel}
    mapped = set()
    for rel, criterion in criteria:
        ident = criterion["id"]
        if ident not in found:
            audit.error(audit.root / rel, f"unknown Requirement ID {ident}")
        elif found[ident]["retired"]:
            audit.error(audit.root / rel, f"retired Requirement ID {ident}")
        else:
            mapped.add(ident)
    for ident, item in found.items():
        path = audit.root / item["path"]
        if item["mandatory"] and ident not in mapped:
            audit.error(path, f"missing acceptance criterion for {ident}")
        for replacement in item["replacements"]:
            if replacement not in found:
                audit.error(path, f"unknown replacement ID {replacement}")
            elif replacement == ident:
                audit.error(path, f"self replacement ID {replacement}")
    if base is not None:
        audit_requirement_history(audit, integrity, base, found)


def audit_requirement_history(audit, integrity, base, current):
    """Prevent silent removal and reactivation; allow stable IDs to move."""
    from .integrity import git

    tree = integrity.tree(base, ".")
    if tree is None:
        return
    for name, (mode, _, oid) in sorted(tree.items()):
        if mode not in {"100644", "100755"} or not is_specification(Path(name)):
            continue
        try:
            previous, _, _ = parse_specification(
                git(audit.root, "cat-file", "blob", oid).decode("utf-8")
            )
        except (OSError, UnicodeError, subprocess.CalledProcessError):
            audit.error(audit.root / name, "historical specification unreadable")
            continue
        for item in previous:
            ident = item["id"]
            if ident not in current:
                audit.error(audit.root / name, f"Requirement ID removed: {ident}")
            elif item["retired"] and not current[ident]["retired"]:
                audit.error(
                    audit.root / current[ident]["path"],
                    f"retired Requirement ID reactivated: {ident}",
                )
