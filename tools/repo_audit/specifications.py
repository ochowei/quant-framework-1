"""Minimal SPEC-009 audit of candidate Markdown requirement definitions."""

import re

DEFINITION = re.compile(
    r"### ([A-Z][A-Z0-9]*-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})) — \S.*"
)
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
SECTION = re.compile(r"#{1,2}(?:\s|$)")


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


def definitions(text):
    """Yield canonical headings in Requirements, including retired definitions."""
    in_requirements = False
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
        if SECTION.match(line):
            in_requirements = line == "## Requirements"
            continue
        if in_requirements:
            match = DEFINITION.fullmatch(line)
            if match:
                yield match.group(1), number


def audit_specification_ids(audit):
    """Reject duplicate identities in the selected candidate, not references."""
    first_seen = {}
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
        for ident, line in definitions(text):
            location = f"{rel.as_posix()}:{line}"
            if ident in first_seen:
                audit.error(
                    path,
                    f"duplicate Requirement ID {ident}: "
                    f"{first_seen[ident]} and {location}",
                )
            else:
                first_seen[ident] = location
