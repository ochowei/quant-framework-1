---
name: manage-lib
description: Create, update, rename or delete a reusable Python module or package in libs/; maintain callers, tests and references.yaml.
---

# manage-lib

## Specification-driven workflow

Inputs: requested reusable capability, caller/API constraints, dependencies, existing implementation and authorized scope. Read specs/specification-standard.md and specs/repository/{asset,dependency,verification}.md. Inspect reuse candidates; use manage-spec for public contract changes. Define applicable acceptance and genuine Red/Green for new or corrected behavior. Use shared Lib Spec/Feature/tests, or co-locate for a justified complex Lib. Output: API/implementation, focused verification, caller/reference changes and PR evidence. Stop if the change introduces prohibited dependencies or expands scope. Existing lifecycle instructions remain effective.

Read root AGENTS.md and the applicable Specs first; docs/asset-contract.md is their navigation index. Inspect the current tree, relevant references and Git status before edits. Work on a branch, preserve unrelated changes, and never merge without authorization. Do not invent references, data, results or lockfiles. Do not publish private links, credentials or restricted data. After changes run `uv run --locked python tools/check_repo.py`, `uv run --locked pytest`, `uv run --locked ruff check .` and `uv run --locked ruff format --check .`. Report actual results. Submit every formal repository change through a PR (open one or update the existing PR for the task); do not commit directly to main or merge automatically. Read-only work needs no PR. If unable to submit a PR, report the blocker.

## Add
- Search for existing functionality. Add a single .py module or a package directory containing __init__.py; provide a clear API, docstrings and focused tests. Record dependencies in the appropriate project and regenerate its lockfile when changed.
- Do not depend on Framework or Script code; other Lib imports must be acyclic. Only register known public external references in libs/references.yaml using paths relative to libs/.

## Update / rename
- Apply ARCH-031/ASSET-025: inspect changed API and behavior against affected Specs, docstrings/usage documentation, imports, tests, scripts, Framework callers and source references. Reconcile necessary current changes within authorized scope. Preserve compatibility when feasible; update callers and the reference key when renamed. Record breaking changes. Historical commit/path references remain immutable.

## Delete
- Search active imports and callers, references and formal result indexes. Resolve dependencies before removal; do not delete callers or historical results automatically. Remove the matching current references.yaml key. Report external notes needing edits; do not edit them without authorization.
