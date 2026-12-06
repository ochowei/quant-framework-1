# Agent instructions

## Scope

Keep this repository small. The four core asset types are Framework, Dataset, Lib, and Script. Do not introduce a research-management platform, registry service, or mandatory project CLI without explicit approval.

- Frameworks are independently usable packages; avoid direct dependencies between frameworks. Each can have its own dependencies, tests, configuration and entry point. Internal code need not be extracted unless reuse justifies it.
- Datasets define data and provenance; keep definitions separate from immutable snapshots.
- Libs are reusable modules. Libs may depend on other libs, but not cyclically or on frameworks/scripts.
- Scripts remain single executable Python source files. They may use libs, datasets and one or more frameworks; use separate processes if environments conflict.

## Development

- Default to Python 3.12 and uv. Keep `pyproject.toml` and real generated `uv.lock` files consistent. Use locked installs and runs for routine work; regenerate the lockfile deliberately when dependencies change and review it in the PR. Do not fabricate lockfiles. Run pytest, Ruff lint and Ruff formatting checks when possible.
- Preserve existing behavior; use focused tests for changes. Avoid unnecessary abstractions and empty modules.
- Submit every formal repository change through a PR: work on a branch, open or update the task PR, and do not commit directly to main. Read-only work needs no PR. Never merge automatically; merge only with explicit authorization. If unable to submit a PR, report the blocker. Do not force-push, alter repository visibility or change the agreed architecture without authorization.
- Never commit secrets, credentials, restricted data, personal note links, private storage identifiers or private research content to a public repository. Check data licensing and access permissions before committing or sharing files. Do not modify external documents without authorization.

## Asset metadata

Use stable IDs for Framework and Dataset. Framework metadata belongs in `framework.yaml`, Dataset metadata in `dataset.yaml`. Record both sides of Framework–Dataset relationships: `uses/used-by`, `produces/produced-by`, `supports/supported-by`. The framework side is authoritative; update the reverse index together. A support relationship is not evidence of actual execution. Dataset lineage is recorded separately in snapshot metadata.

Use `references` in Framework/Dataset metadata and the per-directory `references.yaml` for libs/scripts. Record known external document title, type, locator, relationship, and optional version; include vault identity for Obsidian references. Do not fabricate or expose private references. Keep paths current after renames. Formal research references exact Git commits and actual snapshot IDs rather than mutable branches.

## Research integrity

- Formal research must record exact code commit, actual dataset snapshots, parameters, execution command and environment, applicable random seeds, validation rules, and result location.
- Avoid look-ahead and survivorship bias. Verify point-in-time availability and distinguish in-sample, validation and out-of-sample periods. Include transaction costs and benchmark assumptions when relevant. A fixed data snapshot alone is not proof of point-in-time correctness.
- Preserve failed runs and the full searched candidate set, not only winners. Never invent results or label unexecuted tests as passed. Do not overwrite formal results.
- Keep snapshot content immutable. Record its source, acquisition time, coverage, integrity hash, validation status and retain one official copy with verified backups as needed. No storage platform, archive format, storage identifier or location metadata field is prescribed. If the official data is unavailable or its hash differs, report the problem; never substitute a different version silently.
- Keep local outputs in `outputs/local/`, grouped by asset and unique execution ID. For formal results, preserve complete output and reproducibility information, verify SHA-256, and commit a safe, verified index in `outputs/index/`. Preserve access to the actual evidence without publishing private storage details; no specific storage platform or location field is required. Do not rely on external notes or chat history for execution.

## Asset maintenance skills

Use the matching repo-local skill under .agents/skills/ for Framework, Dataset, Lib or Script additions, updates and deletions. Use audit-repo for read-only compliance review. Read docs/asset-contract.md for the machine-checkable contract. Run `uv run --locked python tools/check_repo.py` before submitting a PR; CI enforces this in addition to pytest and Ruff. Inspect active and historical dependencies before deletion; preserve formal results and snapshots. Never automatically delete remote files or edit external notes.

## Implementation plan skill

When creating, updating, reviewing, restructuring or tracking an implementation plan, read and follow `.agents/skills/manage-implementation-plan/SKILL.md`. Its complete versioned standard is authoritative for plan documents; external drafts or backups are not required for execution. Plan maintenance does not authorize execution of the plan, scope expansion, or changes to acceptance criteria. Preserve the four core asset types and existing asset maintenance skills.

## Repository audit

Run static and dependency checks with `uv run --locked python tools/check_repo.py`. For history-sensitive changes, also supply `--base <exact-base-commit>`; CI compares the actual merge tree or main push against the event base. Preserve immutable result indexes, Snapshot identity and lineage. Review evidence and private-link/ambiguous-import findings manually. Do not grant or assume a Snapshot-removal exception without explicit authorization. See docs/asset-contract.md for detailed rules.
