# Asset contract

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Define the concrete structure, metadata, references and maintenance obligations for the four asset types. The architectural responsibilities and dependency directions are defined by ARCH-002–010.

## Scope

Frameworks, Dataset registration identity, Libs, Scripts and shared references. Dataset semantics and history are in the dataset and Snapshot contracts. Existing asset shapes remain supported.

## Requirements

### ASSET-001 — Framework structure

A Framework MUST occupy one directory named for its stable ID under frameworks/ and contain README.md, framework.yaml, pyproject.toml, uv.lock, src/ and tests/. Examples MAY be included when useful.

### ASSET-002 — Framework package

The Framework src/ MUST contain a Python package with __init__.py and the tests/ directory MUST contain a Python test file.

### ASSET-003 — Asset ID syntax

Framework and Dataset directory IDs MUST match their metadata ID and use the existing syntax: lowercase letter or digit first, then lowercase letters, digits, hyphens or underscores.

### ASSET-004 — Framework metadata

framework.yaml MUST include id, description, datasets and references; version MAY be omitted.

### ASSET-005 — Executable entrypoint

An executable Framework MUST document its actual launch command from the Framework root in entrypoint; when present it MUST be a nonempty string. A library-only Framework MAY omit entrypoint.

### ASSET-006 — Entrypoint execution

The actual executable Framework entrypoint MUST be verified in its intended environment; a valid string alone is not proof of executability.

### ASSET-007 — Framework documentation

A Framework README MUST describe purpose, architecture, usage, dependencies, applicable entrypoints and limitations.

### ASSET-008 — Dataset registration

A Dataset MUST occupy one directory under datasets/ and contain dataset.yaml. Schema and snapshots/ MAY be included as needed; actual data is not required to register a definition.

### ASSET-009 — Dataset metadata

dataset.yaml MUST include id, version, description, frequency, timezone, format, sources, frameworks, references, price_adjustment, availability and schema.

### ASSET-010 — Dataset source identity

sources MUST be a nonempty list of mappings with unique id and nonempty provider.

### ASSET-011 — Relationship schema

Framework–Dataset relationships MUST be entries containing id and relation, with uses/used-by, produces/produced-by and supports/supported-by as the matching forward/reverse pairs.

### ASSET-012 — Relationship consistency

Framework and Dataset metadata MUST maintain both matching sides with no dangling IDs or duplicates. The Framework side is authoritative for changes to the reverse index.

### ASSET-013 — Relationship meaning

A supports relationship MUST NOT be treated as proof of actual execution; data lineage is separate from asset relations.

### ASSET-014 — Lib structure

A Lib MUST be a .py module or a package directory with __init__.py under libs/.

### ASSET-015 — Lib interface

Before creating a new Lib, maintainers MUST check existing functionality; a new Lib MUST expose a clear API with docstrings and focused tests.

### ASSET-016 — Script structure

A Script MUST be one directly runnable .py file immediately under scripts/. Module invocation and direct execution are permitted; no particular main-guard style is required.

### ASSET-017 — Script interface

A Script SHOULD use a clear main entry point and documented command/arguments; it MUST document input datasets, execution timing, parameters and outputs.

### ASSET-018 — Script import safety

Scripts MUST NOT use sys.path hacks to work around dependency or environment boundaries.

### ASSET-019 — Directory support files

README.md, AGENTS.md and references.yaml MAY be used as support files in libs/ and scripts/, without becoming assets.

### ASSET-020 — Reference containers

Framework and Dataset references MUST be lists of mappings in their metadata; libs/references.yaml and scripts/references.yaml MUST map asset-relative paths to such lists.

### ASSET-021 — Reference fields

Each reference MUST contain title and locator and MUST record known type and relation. Unknown type or relation MAY be omitted; version MAY be present and a known version SHOULD be recorded. A reference with type obsidian MUST include vault.

### ASSET-022 — Reference paths

Lib and Script reference keys MUST resolve to existing assets of the appropriate type within their directory, using non-absolute, non-escaping relative paths; a Script key identifies its .py path.

### ASSET-023 — Reference authenticity

References MUST be known and safe to publish; do not fabricate a reference, Dataset or other asset to satisfy a relationship. Private references remain outside public Git.

### ASSET-024 — Stable identity on change

Asset maintenance SHOULD preserve stable IDs where feasible; when changed, update current references and both sides of any affected relationships.

### ASSET-025 — Compatible asset changes

When updating or renaming an asset, maintainers MUST keep applicable callers, package, Asset Specs, operational documentation, metadata, tests, entrypoint, source references, reference keys and output provenance consistent under ARCH-031. Lib compatibility SHOULD be preserved where feasible; record breaking changes.

### ASSET-026 — Deletion impact

Before deletion, maintainers MUST inspect active and historical imports, callers, metadata, references, docs, formal indexes and applicable derived lineage. MUST resolve live dependencies or obtain explicit approved migration before removing an asset.

### ASSET-027 — Deletion scope

Only the requested unused asset or explicitly approved migration target MAY be removed. MUST remove associated current reference keys or reverse links and verify no active dangling references remain.

### ASSET-028 — No cascading deletion

Asset deletion MUST NOT automatically delete callers, Datasets, Snapshots, archives, formal result indexes or remote files, and MUST NOT rewrite Git history. Report external notes needing updates rather than changing them without authorization.

### ASSET-029 — Uncertain deletion

If continued use or historical impact is uncertain, MUST stop and report the blocker; prefer deprecating a Dataset with historical dependencies.

### ASSET-030 — Asset registration preparation

Before creating a Framework, MUST confirm its purpose, stable ID, input/output and independence; inspect existing Libs before extracting shared code.

## Acceptance Criteria

- ASSET-001: Method: pytest — Reject missing required paths; accept a complete Framework without examples.
- ASSET-002: Method: pytest — Reject a missing package initializer or missing Python test file.
- ASSET-003: Method: pytest — Reject mismatched IDs and invalid characters.
- ASSET-004: Method: pytest — Accept required metadata with no version; reject missing required fields.
- ASSET-005: Method: pytest — Reject invalid entrypoint types or blank strings; allow omission for library-only assets.
- ASSET-005: Method: manual-review — Inspect the actual Framework purpose and documented launch command from its root; confirm omission only for library-only Frameworks and refer to ASSET-006 for execution verification.
- ASSET-006: Method: manual-review — Inspect an actual documented command and its execution evidence when applicable.
- ASSET-007: Method: manual-review — Review the README against the actual package and environment.
- ASSET-008: Method: pytest — Accept a definition without data or snapshots; reject missing metadata.
- ASSET-009: Method: pytest — Reject definitions with missing required metadata.
- ASSET-010: Method: pytest — Reject missing, duplicate or invalid source records.
- ASSET-011: Method: pytest — Check each permitted relation pair and reject invalid or malformed entries.
- ASSET-012: Method: pytest — Reject a missing forward/reverse link, dangling ID or duplicate; accept matched pairs.
- ASSET-013: Method: manual-review — Confirm execution and lineage claims use actual evidence, not just supports metadata.
- ASSET-014: Method: pytest — Accept supported module/package shapes; reject unsupported asset forms.
- ASSET-015: Method: manual-review — Review reuse assessment, API documentation and applicable tests.
- ASSET-016: Method: pytest — Accept a valid single-file Script; reject an unsupported Script asset shape.
- ASSET-017: Method: manual-review — Check documented invocation, actual input Datasets, execution timing, parameters and outputs against execution evidence; record justified deviations from the recommended interface.
- ASSET-018: Method: manual-review — Review import/path changes for hacks and use explicit interfaces instead.
- ASSET-019: Method: pytest — Verify support files are not counted as assets.
- ASSET-020: Method: pytest — Validate the list/map forms and reject dangling or malformed references.
- ASSET-021: Method: pytest — Reject missing required fields and missing vault for an Obsidian reference; permit optional fields.
- ASSET-021: Method: manual-review — Compare actual reference entries with their known source type and relationship; verify unknown fields are not fabricated and optional version is handled appropriately.
- ASSET-022: Method: pytest — Reject absolute, escaping and nonexistent keys.
- ASSET-023: Method: manual-review — Check sources and visibility before publication; verify references refer to real assets.
- ASSET-024: Method: manual-review — Review rename impacts and consistent current references without rewriting pinned history.
- ASSET-025: Method: manual-review — Review affected callers, implementation, Asset Specs, operational documentation, metadata, tests, entrypoint, source references and reference keys against existing and changed behavior, provenance and breaking-change disclosures under ARCH-031.
- ASSET-026: Method: manual-review — Review impact analysis and approval or resolved references prior to deletion.
- ASSET-027: Method: manual-review — Compare requested unused asset or approved migration target with actual deletion; confirm associated current reference keys or reverse links were removed and no active dangling references remain.
- ASSET-028: Method: manual-review — Confirm original histories, callers, other assets, Snapshots, formal indexes and archives survive deletion; verify Git history preservation, no automatic remote deletion, and authorized external changes or reported external notes.
- ASSET-029: Method: manual-review — Inspect the decision log and retained evidence for unresolved usage.
- ASSET-030: Method: manual-review — Review creation inputs, asset classification and reuse assessment.

Criteria are acceptance obligations, not claims of execution. Historical migration checks and gaps are retained in the [contract index](../../docs/asset-contract.md#historical-provenance). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) provides operating guidance. The [contract index](../../docs/asset-contract.md) links the authoritative domain Specs; source mappings are historical evidence, not a second authority or registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records.
