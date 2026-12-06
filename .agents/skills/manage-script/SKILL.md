---
name: manage-script
description: Create, update, rename or delete a standalone executable Python research Script in scripts/; maintain execution instructions, tests and references.yaml.
---

# manage-script

Read root AGENTS.md and docs/asset-contract.md first. Inspect the current tree, relevant references and Git status before edits. Work on a branch, preserve unrelated changes, and never merge without authorization. Do not invent references, data, results or lockfiles. Do not publish private links, credentials or restricted data. After changes run `uv run --locked python tools/check_repo.py`, `uv run --locked pytest`, `uv run --locked ruff check .` and `uv run --locked ruff format --check .`. Report actual results. Submit every formal repository change through a PR (open one or update the existing PR for the task); do not commit directly to main or merge automatically. Read-only work needs no PR. If unable to submit a PR, report the blocker.

## Add
- Add exactly one directly runnable .py file per Script in scripts/; prefer a main entry point and documented command/arguments. Reuse libs and Frameworks instead of copying shared functionality. Use root uv environment or optional PEP 723 for genuinely isolated scripts; generate the matching .py.lock with uv lock --script and preserve it on rename. Do not use sys.path hacks.
- Document input datasets, execution timing, parameters and outputs. Use fixed snapshots for formal research and outputs/local/<asset>/<execution-id>/ for local results. Record exact commit and reproducibility details for formal runs.
- Record known public references in scripts/references.yaml by relative .py path. Add focused tests under tests/ where needed. Never run a live trading operation as part of verification.

## Update / rename
- Preserve intended behavior and output provenance. Update callers, tests and reference key. Do not overwrite previous formal outputs or pinned commit/path references.

## Delete
- Inspect callers, active references and formal output indexes; remove only the requested script after resolving active dependencies. Remove its current reference key. Preserve archived outputs and history. Report external references needing manual updates.
