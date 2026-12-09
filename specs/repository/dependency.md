# Dependency and environment contract

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Define how the repository preserves independent Python environments and checks dependency boundaries in ARCH-008 and ARCH-009.

## Scope

Code import direction, environments, lockfiles and the static audit's limits.

## Requirements

### DEP-001 — Default environment

The repository MUST use CPython 3.13.5 as its current default runtime and uv for locked installation and execution. Root project metadata, .python-version, current CI and environment verification must remain consistent with this exact runtime. Frameworks migrated to the current default MUST declare a compatible Python range and pin the actual 3.13.5 runtime independently. Historical experiments and reproductions MUST retain their explicitly pinned interpreter versions, locks and evidence; a historical pin does not change the current default.

### DEP-002 — Generated locks

Each applicable pyproject.toml MUST have a real uv-generated consistent uv.lock. Deliberate dependency changes require regenerating with uv and reviewing the lock with project changes in the PR; do not fabricate locks.

### DEP-003 — Framework TOML structure

A Framework project TOML MUST contain nonempty project.name and its lock TOML must contain integer version; structural success is not proof of installation or generated lock validity.

### DEP-004 — Independent environment validation

Affected Frameworks MUST have their dependencies, lockfile and tests validated in their own environments; do not force incompatible requirements into root or another Framework environment.

### DEP-005 — Script execution environment

A Script MAY use the root uv environment or genuine isolated PEP 723 inline dependencies; root library users run from the repository root (for example module invocation), and incompatible environments coordinate via separate processes under ARCH-008.

### DEP-006 — Script lock pairing

Status: RETIRED

Reason: Split independently verifiable obligations under the approved SEM-04 migration; original obligations preserved in the replacements.

Replaced-by: DEP-009, DEP-010, DEP-011

### DEP-007 — Static import audit

The dependency checker MUST use ordinary absolute/relative Python AST imports and registered asset/module paths, including Framework src package names, to enforce ARCH-008 and ARCH-009. Distinguish internal imports from cross-asset cycles; report cycle chain and source location.

### DEP-008 — Dynamic dependency review

Unresolved external imports are not repository assets; ambiguous internal names MUST be reported for review. Dynamic imports, plugins, subprocesses, path changes and environment-dependent resolution require manual review; static checks are not a dependency solver or proof of actual dependency resolution.

### DEP-009 — Script lock structure

PEP 723 Scripts MUST have valid inline TOML and matching .py.lock. Ordinary root-environment Scripts MUST NOT have sidecar locks; orphan locks and malformed metadata are errors.

### DEP-010 — Actual isolated Script lock generation

Isolated PEP 723 Script locks MUST be generated with uv lock --script and match the inline dependencies.

### DEP-011 — Script lock preservation on rename

A rename of an isolated PEP 723 Script MUST preserve its matching .py.lock pair.

## Acceptance Criteria

- DEP-001: Method: pytest — Verify current project constraints, exact Python 3.13.5 runtime in current locked CI, and preservation of explicitly pinned historical environments.
- DEP-002: Method: manual-review — Review lock generation, configuration and locked install evidence.
- DEP-003: Method: pytest — Reject invalid TOML, missing project.name or noninteger lock version.
- DEP-004: Method: manual-review — Review independent locked test/installation evidence and applicable commands.
- DEP-005: Method: manual-review — Check actual invocation, dependencies and isolation.
- DEP-009: Method: pytest — Reject invalid inline TOML, missing/extra/orphan locks; accept valid isolated and root cases.
- DEP-010: Method: manual-review — Inspect actual uv lock --script generation, consistency with inline dependencies and matching locked execution in the intended environment.
- DEP-011: Method: manual-review — Inspect applicable rename before/after paths and actual matching lock pair preservation.
- DEP-007: Method: pytest — Check reverse imports, cross-Framework imports, legal Lib imports and cycle reports.
- DEP-008: Method: manual-review — Inspect REVIEW findings, runtime paths and actual environment evidence.

Criteria are acceptance obligations, not claims of execution. Historical migration checks and gaps are retained in the [contract index](../../docs/asset-contract.md#historical-provenance). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) provides operating guidance. The [contract index](../../docs/asset-contract.md) links the authoritative domain Specs; source mappings are historical evidence, not a second authority or registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records.
