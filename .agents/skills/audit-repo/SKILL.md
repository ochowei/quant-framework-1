---
name: audit-repo
description: Audit repository structure, Framework and Dataset metadata, Snapshot manifests, historical result integrity, dependency direction and cycles, bidirectional links, Lib and Script reference paths, and Python quality checks; report violations without mutating assets.
---

# audit-repo

## Specification and execution evidence

Inputs: requested audit scope, exact candidate/base SHA where applicable, relevant Specs and actual evidence. Read specs/specification-standard.md and specs/repository/{verification,governance}.md as the applicable contracts. Check specification structure, ID/history and criteria with the existing checker, and run the applicable locked test command with `--strict-markers --verify-scenarios --traceability-report=<authorized-temporary-path>`. A report contains structural T, executed E and verified V counts; non-test method declarations are not passing evidence. Use `--require-complete-traceability` for complete mapping checks; root CI checks mapping completeness and reports actual verification separately. Record all actual gate outcomes and separate REVIEW, BLOCKED, NOT_RUN and UNVERIFIED items. Review relevant independent Framework environments, actual artifacts and methodological limits separately. Output: read-only findings with scope, evidence, status and blockers; do not fix anything or approve exceptions without separate authorization. The operating commands below implement the applicable Specs.

Read AGENTS.md and the applicable Specs via docs/asset-contract.md. From repository root run:

```sh
uv sync --locked
uv run --locked python tools/check_repo.py
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

The checker is read-only and returns nonzero for structural/metadata violations. Review path-qualified errors. Inspect Git diff, run the Change Audit with the correct exact base SHA, and manually assess dynamic dependencies, actual data availability, licensing, private references, evidence and research bias. Static checks do not establish these properties. Check independent Framework lockfiles/tests in their own environments when affected. Report failures and unverified checks separately. Do not fix, delete or publish anything unless requested. If asked to fix, use the matching asset maintenance skill and re-run the audit. Submit formal fixes through a branch and PR under AGENTS.md; never merge automatically. A read-only audit requires no PR.

For applicable commit-based development under VER-020, identify the exact base and candidate, inspect `git log`, ancestry (for example `git merge-base --is-ancestor`) and `git show`/`git diff` for each capability's referenced stages. Review actual requirements, Feature scenarios, tests, stage responsibilities, scope and exceptions, and confirm Red/Green evidence under VER-011 matches the exact tested states and preserved assertions. Distinguish initial characterization passes from Red; no retrospective fabricated cycle. Reuse existing checks, not a new history checker or report. Before acceptance inspect actual merge settings and, after authorized merge, original stage SHAs in main ancestry and main CI. Verify activation and reviewed applicability; if settings or execution evidence cannot be read, report BLOCKED or UNVERIFIED as appropriate. History and message order alone do not establish actual chronology; record semantic limits and evidence gaps rather than claiming PASS.

For semantic consistency review under ARCH-031 and applicable SPEC-002/ASSET-025, compare the candidate diff and affected current contracts, implementation, tests, metadata, documentation and references. Review affected Spec sections, terminology and docs/glossary.md entries/references (checking term-to-code mappings, Effective/Planned status, versions and affected docs against authoritative Specs) and actual capability/usage; respect authoritative scope and pinned history. Record reviewed scope, findings, disposition and unresolved items separately from automated evidence in the existing PR or plan. Do not infer repository-wide coverage or mutate assets during read-only review.

For deliverable lifecycle review (GOV-011/012), inspect the proposed diff, temporary or obsolete files, purpose-based naming, evidence retention and affected references. Distinguish protected research records from historical plan material. Record concise findings in the existing PR or external plan; do not introduce a separate registry or modify anything during read-only review.

IP-05A: inspect both blocking errors and separate REVIEW findings for possible private links. The checker scans tracked candidate paths; review untracked additions before staging/pushing. Static audit does not verify remote access or installed Framework dependencies. Never paste credential values into reports.

IP-05B/C: run `uv run --locked python tools/check_repo.py --base <exact-base-commit>` with complete Git history for historical protection. Without a base, explicitly report Change Audit NOT RUN. Check pinned result and lineage references, immutable records, and dependency errors. Review possible private links, metadata change evidence and ambiguous imports separately. Do not authorize Snapshot removal yourself; the normal CI path never allows an exception.
