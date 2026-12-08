# Snapshot and historical data integrity

Spec category: Repository

Migration status: MIGRATION_CANDIDATE (not final cutover)

## Objective

Protect actual source bytes, immutable snapshot identity and reproducible lineage while allowing explicitly reviewed metadata changes.

## Scope

Dataset Snapshot manifests, content, hashes, storage, lineage, change and removal audit. Result index rules are separate.

## Requirements

### SNAP-001 — Acquired data only

Register a Snapshot manifest only for actual acquired data; a manifest MUST NOT imply acquisition that has not occurred.

### SNAP-002 — Manifest identity

A Snapshot MUST have a manifest at datasets/<id>/snapshots/<snapshot-id>.yaml with id matching the filename stem. Snapshot IDs start with an ASCII letter or digit and use letters, digits, underscores, dots and hyphens.

### SNAP-003 — Manifest fields

A Snapshot manifest MUST record dataset_version, source_id matching a registered source, acquired_at as a timezone-aware ISO timestamp, coverage.start/end, sha256, validation.integrity and validation.point_in_time.

### SNAP-004 — Snapshot status vocabulary

Snapshot validation.integrity and validation.point_in_time MUST each use passed, failed or unverified; these existing values are distinct from general verification statuses.

### SNAP-005 — Coverage endpoints

Snapshot coverage endpoints MUST both be ISO dates or both timezone-aware ISO timestamps, with start no later than end; timestamps compare actual instants. Reject mixed granularity and naive timestamps.

### SNAP-006 — SHA-256 format

Snapshot sha256 MUST be 64 hexadecimal characters.

### SNAP-007 — Exact-byte digest

By default the top-level SHA-256 MUST describe exact preserved file/archive bytes; verify actual bytes before using a Snapshot and report unavailable data or a mismatched hash without silently substituting another version.

### SNAP-008 — Snapshot members

For multi-file Snapshots, members MUST be a nonempty list of mappings with a unique safe relative path and sha256 for every actual member. A single-file Snapshot MAY omit members. Actual member bytes are verified under SNAP-010.

### SNAP-009 — Canonical manifest digest

For a collection without one official byte stream, hash_scope: manifest MAY be used. Then sha256 MUST hash UTF-8 JSON of the path-sorted array of {path, sha256} mappings with lowercase hashes, sorted keys, no whitespace (comma/colon separators), no trailing newline and ensure_ascii=False.

### SNAP-010 — Member bytes evidence

A validated declared-member digest MUST NOT be accepted as proof of actual member bytes; independently verify member content.

### SNAP-011 — Derived lineage fields

A derived Snapshot MUST record lineage.git_commit (full code commit), upstream (nonempty list of {id, snapshot}, optionally git_commit for a different pinned input), parameters (mapping, possibly empty) and nonempty transformation.

### SNAP-012 — Pinned lineage resolution

Upstream references MUST resolve at the lineage code commit unless an explicit pinned upstream commit is provided. Missing commits/metadata, self-references and duplicate upstream inputs are errors.

### SNAP-013 — Lineage evidence

Actual transformation code, parameters and source bytes MUST be reviewed against lineage evidence; valid metadata does not prove the transformation ran.

### SNAP-014 — Immutable Snapshot content

Registered Snapshot identity and content MUST NOT be overwritten; changed content requires a new Snapshot ID. Change Audit protects identity, source, acquisition time, coverage, hash, hash_scope, members and lineage, as well as original dataset_version.

### SNAP-015 — Validation metadata correction

A change to Snapshot validation status or validation evidence MUST include new nonempty validation_evidence; human review is required and text alone is not proof.

### SNAP-016 — Other metadata correction

A correction to a non-protected Snapshot metadata field MUST have new nonempty change_reason; the reason is subject to human review.

### SNAP-017 — Official copy

Each Snapshot MUST have one official copy with verified backups or caches as needed. No storage provider, archive format, storage ID or location field is prescribed; actual authorized access MUST be preserved and private locators MUST NOT be published.

### SNAP-018 — Relocation

A Snapshot relocation MUST verify the identical content hash and record the migration without changing protected identity or bytes.

### SNAP-019 — Removal default

Snapshot removal MUST be blocked by default, including apparently unused Snapshots.

### SNAP-020 — Referenced removal

References in either the base or candidate formal result indexes or derived lineage MUST block Snapshot removal regardless of exception.

### SNAP-021 — Scoped removal review

An authorized reviewer MAY use Change Audit with --allow-snapshot-removal <exact-path> and --removal-reason <reason> only after verifying historical references, retained evidence and explicit approval. Normal CI MUST NOT supply this exception; any exceptional CI change requires separate authorization and scoped review.

### SNAP-022 — Removal evidence retention

An approved removal MUST preserve historical Git objects and actual research evidence; no history rewrite, CI bypass or automatic external data deletion.

## Acceptance Criteria

- SNAP-001: Method: data-validation — Verify source evidence and acquired bytes against the registered manifest.
- SNAP-002: Method: pytest — Reject a filename/ID mismatch or invalid identifier.
- SNAP-003: Method: pytest — Reject missing or invalid manifest fields, source references and acquisition timestamp.
- SNAP-004: Method: pytest — Reject values outside the existing manifest vocabulary.
- SNAP-005: Method: pytest — Check valid ranges, invalid order, mixed dates/timestamps and timezone handling.
- SNAP-006: Method: pytest — Reject missing or incorrectly formatted hashes.
- SNAP-007: Method: data-validation — Hash the actual preserved input bytes and compare to the manifest.
- SNAP-008: Method: pytest — Reject invalid, escaping or duplicate member paths and malformed member hashes.
- SNAP-008: Method: manual-review — Determine whether the actual Snapshot contains multiple files and compare the complete member inventory with the declared nonempty list; verify actual member bytes under SNAP-010.
- SNAP-009: Method: pytest — Compare known canonical manifest digest and reject a changed or invalid digest.
- SNAP-010: Method: data-validation — Retrieve and hash the actual members against their declared digests.
- SNAP-011: Method: pytest — Reject invalid lineage shapes, missing required fields or empty upstream.
- SNAP-012: Method: pytest — Reject missing, self or duplicate input references; accept valid pinned lineage.
- SNAP-013: Method: manual-review — Inspect actual code and execution/source evidence.
- SNAP-014: Method: gherkin — Reject a protected change to an existing Snapshot; accept new content under a new ID while preserving the original.
- SNAP-015: Method: pytest — Reject missing/reused evidence and accept an allowed correction with new evidence for review.
- SNAP-016: Method: pytest — Reject missing or reused reasons; accept a permitted correction with new reason for review.
- SNAP-017: Method: manual-review — Review official copy, access, backups and storage-neutral metadata.
- SNAP-018: Method: data-validation — Verify same hash before/after relocation and inspect migration record.
- SNAP-019: Method: pytest — Reject removal without explicit scoped authorization.
- SNAP-019: Method: gherkin — Reject removal of an apparently unused registered Snapshot without authorization.
- SNAP-020: Method: pytest — Reject deletion of a referenced Snapshot even with an exception argument.
- SNAP-020: Method: gherkin — Reject removal of a Snapshot referenced by a formal result even when the exception is requested.
- SNAP-021: Method: manual-review — Review exact removal path/reason, history, approval and normal CI configuration; reject broad or unused exceptions.
- SNAP-022: Method: manual-review — Inspect history, retained evidence and authorized scope after removal.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) and [asset contract](../../docs/asset-contract.md) remain effective during migration. Source mappings are maintained as historical migration evidence, not as a new requirement registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No premature authority cutover.
