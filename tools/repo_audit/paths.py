"""Select repository candidate paths without importing research dependencies."""

import os
import subprocess
from pathlib import Path

IGNORED_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}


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
