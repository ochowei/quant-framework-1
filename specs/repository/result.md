# Formal result preservation

Spec category: Repository

Migration status: MIGRATION_CANDIDATE (not final cutover)

## Objective

Maintain immutable and independently retrievable formal execution evidence and safe historical indexes.

## Scope

Local outputs and formal index shape, references, integrity and correction. ARCH-013–015 and ARCH-022 define the higher-level obligations.

## Requirements

### RESULT-001 — Local output layout

Local run outputs MUST use outputs/local/<asset>/<execution-id>/ and remain ignored by Git.

### RESULT-002 — Complete preservation

Formal runs MUST preserve complete results and reproducibility evidence, verify SHA-256, and ensure actual authorized retrieval without reliance on chat or external notes. No storage provider, archive format or location metadata field is mandated; private storage details remain outside Git. Execution independence is governed by EXP-013.

### RESULT-003 — Index location

Each formal execution MUST have one Git-tracked flat .yaml index directly under outputs/index/.

### RESULT-004 — Index fields

A formal index MUST record nonempty asset, git_commit, execution_id, command and sha256; datasets is a list of {id, snapshot}, empty only if no Dataset was used.

### RESULT-005 — Index hash and asset path

Index sha256 MUST be 64 hexadecimal digits and asset MUST be a safe relative asset path.

### RESULT-006 — Pinned index references

Formal index git_commit MUST be a full Git commit containing the actual asset and every referenced Snapshot manifest; resolve references there, not the current checkout. The commit must be reachable from candidate HEAD; missing or unreachable history fails closed with no fallback to main.

### RESULT-007 — Index immutability

Existing formal result indexes MUST be byte-immutable and MUST NOT be removed, including when an asset is renamed or deleted. A correction requires a new index with a new execution ID; retain prior indexes and results.

### RESULT-008 — Actual registration

Register a formal index only for an actual preserved result with verified content and hash; execution IDs MUST be unique.

## Acceptance Criteria

- RESULT-001: Method: pytest — Verify local output location and ignore policy.
- RESULT-002: Method: manual-review — Retrieve actual result and evidence, verify hash and review safe storage/access without requiring private Git metadata.
- RESULT-003: Method: pytest — Reject invalid index location or duplicate execution record.
- RESULT-004: Method: pytest — Reject missing/invalid fields or non-list datasets.
- RESULT-004: Method: manual-review — Compare the indexed Dataset and Snapshot entries with actual execution inputs; permit an empty list only when execution used no Dataset.
- RESULT-005: Method: pytest — Reject malformed hash or unsafe asset path.
- RESULT-006: Method: pytest — Reject invalid, missing or unreachable commit and unresolved asset/Snapshot paths; accept pinned historical paths after rename.
- RESULT-007: Method: pytest — Reject edited bytes or removed historical index; accept a new uniquely identified correction.
- RESULT-007: Method: gherkin — Reject historical index edit and removal; accept a correction with a new execution ID and unchanged original index.
- RESULT-008: Method: manual-review — Inspect actual run, hash and evidence before indexing; do not fabricate results.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) and [asset contract](../../docs/asset-contract.md) remain effective during migration. Source mappings are maintained as historical migration evidence, not as a new requirement registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No premature authority cutover.
