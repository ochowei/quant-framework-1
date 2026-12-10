---
name: manage-framework
description: Create, update, rename or delete a research Framework in frameworks/; maintain metadata, tests, dependencies and Dataset reverse links.
---

# manage-framework

## Specification-driven workflow

Inputs: requested Framework capability/lifecycle change, stable ID, affected callers, applicable requirements and authorization. Read specs/architecture.md, specs/specification-standard.md, specs/repository/asset.md, dependency.md and verification.md (under specs/repository/). For a public behavior change, use manage-spec first; add applicable Framework-local Spec, Feature and tests, and retain genuine Red/Green evidence. Run the Framework's own locked install and tests, not merely the root environment. Resolve conflicting dependencies through explicit interfaces or separate processes. Output: scoped PR, metadata/relationship changes, execution and validation evidence, limitations. Stop on unresolved independence, dependency, historical reference or approval problems. Existing add/update/delete instructions below remain effective.

Read root AGENTS.md and the applicable Specs first; docs/asset-contract.md is their navigation index. Inspect the current tree, relevant references and Git status before edits. Work on a branch, preserve unrelated changes, and never merge without authorization. Do not invent references, data, results or lockfiles. Do not publish private links, credentials or restricted data. After changes run `uv run --locked python tools/check_repo.py`, `uv run --locked pytest`, `uv run --locked ruff check .` and `uv run --locked ruff format --check .`. Report actual results. Submit every formal repository change through a PR (open one or update the existing PR for the task); do not commit directly to main or merge automatically. Read-only work needs no PR. If unable to submit a PR, report the blocker.

## Add
- Confirm purpose, stable ID, inputs/outputs and independence from other Frameworks. Inspect existing libs before extracting shared code.
- Create frameworks/<id>/README.md, framework.yaml, pyproject.toml, src/<package_name>/ and tests/. Generate its own uv.lock with uv (never fabricate). Add examples only if useful.
- Document usage, limitations and dependencies. For executable frameworks set entrypoint in framework.yaml to the actual launch command from the framework root; library-only frameworks may omit it. Verify the command in the intended environment. Set datasets and references lists; register each Dataset relationship on both sides. Do not create fake Datasets to satisfy references.

## Update / rename
- Preserve stable ID where possible. Apply ARCH-031/ASSET-025: review the changed capability against affected Asset Spec sections, README (including method identity, usage and limitations), package, tests, callers, metadata and source references; reconcile necessary changes, including entrypoint when the launch command changes. If ID must change, update Dataset reverse links and current references. Retain historical pinned commits and output indexes.
- Regenerate the framework lockfile when dependencies change and test within its own environment. Do not add direct Framework-to-Framework dependencies.

## Delete
- Search usages (imports, calls, metadata, docs, external-reference indexes) and formal result indexes first. Explain impact; delete only the requested asset after resolving live dependencies or obtaining explicit approval for the migration.
- Remove matching Dataset reverse links. Do not cascade-delete Datasets, snapshots, archives or historical result indexes. Keep history; do not rewrite Git or delete external documents.
- Verify no active references remain, report any external references requiring manual updates.
