# Dataset semantics and provenance

Spec category: Repository

Migration status: MIGRATION_CANDIDATE (not final cutover)

## Objective

Define canonical Dataset semantics independently of the bytes preserved by Snapshots.

## Scope

Registered Dataset definitions, source semantics, definition versions and data storage policy.

## Requirements

### DATA-001 — Price adjustment

price_adjustment MUST be a nonempty string describing the convention, including splits and dividends where applicable. Use not_applicable for data without prices and unknown for an unestablished convention.

### DATA-002 — Availability semantics

availability MUST be a mapping with nonempty timestamp and known_at strings describing observation time and actual availability, including publication lag and revision caveats. Use unknown for unverified semantics and not_applicable only if genuinely inapplicable; timezone remains top-level.

### DATA-003 — Schema representation

For structured data, schema MUST contain exactly one of fields (nonempty field-name to nonempty type/description mapping) or path (safe relative .yaml file within the Dataset, containing a top-level fields mapping of the same shape).

### DATA-004 — Unstructured schema

Only genuinely unstructured data MAY use the literal schema value not_applicable; an unknown structured schema MUST NOT use that sentinel.

### DATA-005 — Source compatibility

Materially different source semantics MUST use separate Dataset definitions or explicit source-specific semantics; incompatible values must not be silently mixed or sources silently substituted.

### DATA-006 — Definition version

Meaningful changes to Dataset semantics, including adjustment, availability or schema, MUST change the definition version while preserving prior definitions through pinned commits.

### DATA-007 — PIT evidence

Dataset metadata and fixed Snapshots MUST NOT be treated as proof of point-in-time availability. Unknown or unverified semantics MUST be resolved before a formal study that relies on them.

### DATA-008 — Data placement

Large or restricted data MUST stay out of Git. Small licensed data MAY be committed after licensing and access review; a definition is not a storage location.

### DATA-009 — Historical definition retention

Dataset ID/version changes MUST preserve historical Snapshot and pinned research references; the original Snapshot dataset_version must not be rewritten.

## Acceptance Criteria

- DATA-001: Method: pytest — Reject missing or empty adjustment.
- DATA-001: Method: manual-review — Compare adjustment convention and applicable split/dividend semantics against the actual data source; verify any sentinel is justified.
- DATA-002: Method: pytest — Reject missing or empty availability keys.
- DATA-002: Method: manual-review — Review actual observation/availability meanings, time zone, publication lag, revisions and sentinel use; retain unverified availability where evidence is missing.
- DATA-003: Method: pytest — Reject missing, ambiguous, escaping, invalid or empty schema definitions.
- DATA-004: Method: manual-review — Check sentinel against actual data and documented schema semantics.
- DATA-005: Method: manual-review — Inspect sources and transformation logic for incompatible data and unrecorded substitution.
- DATA-006: Method: manual-review — Compare changed metadata and version against the pinned previous definition.
- DATA-007: Method: manual-review — Review actual source publication/revision evidence for dependent formal studies; record unavailable evidence.
- DATA-008: Method: manual-review — Review size, rights, storage arrangement and actual contents prior to commit.
- DATA-009: Method: manual-review — Compare pinned definitions and snapshot metadata across changes.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) and [asset contract](../../docs/asset-contract.md) remain effective during migration. Source mappings are maintained as historical migration evidence, not as a new requirement registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No premature authority cutover.
