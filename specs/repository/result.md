# Formal result preservation

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Maintain immutable formal Result records with sufficient research conclusions and provenance, verified saved-content integrity, and explicit treatment of original outputs after verification and independent reproduction.

## Scope

Local outputs and versioned formal index/Result shape, references, integrity, retention, correction and history protection. ARCH-013–015 and ARCH-022 define the higher-level obligations.

## Requirements

### RESULT-001 — Local output layout

Local run outputs MUST use outputs/local/<asset>/<execution-id>/ and remain ignored by Git.

### RESULT-002 — Minimally sufficient permanent preservation

Formal Results MUST permanently preserve enough information to understand conclusions, inspect hypothesis outcomes and candidate settings/statuses, trace actual code, Dataset/Snapshot, model/dependency versions, commands, parameters and seeds, inspect necessary validation/reproduction evidence, and verify saved content without relying on chat or external notes. Complete original outputs MUST remain accessible until required output integrity checks, research analysis and independent reproduction finish; afterward, nonessential output MAY be discarded under the predeclared Study retention plan. Apply existing Repository and hosting file/capacity limits. This Spec creates no new numeric size threshold, does not require an external storage provider, and does not permit compression, sharding or Git LFS use to evade capacity governance. A Study-specific contract MAY require additional retained evidence for its fixed research question. Execution independence is governed by EXP-013.

### RESULT-003 — Index location

Each formal execution MUST have one Git-tracked flat .yaml Result record directly under outputs/index/. Legacy records remain valid; new records SHOULD use schema version 2 as specified by RESULT-009.

### RESULT-004 — Index fields

A formal index MUST record nonempty asset, git_commit, execution_id, command and sha256; datasets is a list of {id, snapshot}, empty only if no Dataset was used.

### RESULT-005 — Index hash and asset path

Index sha256 MUST be 64 hexadecimal digits and asset MUST be a safe relative asset path.

### RESULT-006 — Pinned index references

Formal index git_commit MUST be a full Git commit containing the actual asset and every referenced Snapshot manifest; resolve references there, not the current checkout. The commit must be reachable from candidate HEAD; missing or unreachable history fails closed with no fallback to main.

### RESULT-007 — Index immutability

Existing formal result indexes MUST be byte-immutable and MUST NOT be removed, including when an asset is renamed or deleted. A correction requires a new index with a new execution ID; retain prior indexes and results.

### RESULT-008 — Actual registration

Register a formal Result only after an actual formal execution, complete original-output integrity verification, required research analysis and independent reproduction, and verification of the saved Result record's content and hash. Execution IDs MUST be unique. A successful Workflow execution alone MUST NOT be registered as a completed formal Result.

### RESULT-009 — Versioned compact Result record and hash scope

A new schema-version-2 Result record MUST retain the existing top-level execution identity and provenance fields and MUST contain a nonempty `result_record` mapping with the research summary, hypothesis results, complete compact candidate/configuration/status records (including failed or uncompleted candidates where applicable), pinned execution conditions, and required independent-reproduction evidence. Study-specific Specs define the fields needed for their conclusions. Its `sha256` MUST hash the canonical UTF-8 JSON representation of `result_record` using sorted keys, `ensure_ascii=false`, and separators `,` and `:`; `sha256_scope` MUST equal `result_record_canonical_json_v1`. Legacy records without schema version retain their existing bytes and hash interpretation and MUST NOT be rewritten or silently reinterpreted.

### RESULT-010 — Verified original-output disposition

A schema-version-2 Result record MUST store an `execution_evidence` mapping containing `manifest_sha256` for the exact complete execution-manifest bytes and an `output_files` list with one entry for every file in that manifest. Each entry MUST record the safe relative `path`, original `sha256`, `integrity_verified: true`, `disposition`, and `retrievable` status. After required gates, `disposition: discarded_after_required_gates` MUST set `retrievable: false`; a hash is identity evidence, not a retrieval mechanism. Any output that is retained MUST set `disposition: retained` and MUST have been actually saved and retrieval-verified under authorized access; its public Result record MUST NOT expose a private storage locator. The saved `result_record` and its canonical hash MUST be independently verifiable from the Git-tracked index. The recorded member list MUST match the complete original execution manifest; it MUST NOT be selected after observing which outputs support a favorable conclusion.

## Acceptance Criteria

- RESULT-001: Method: pytest — Verify local output location and ignore policy.
- RESULT-002: Method: manual-review — Review the permanent research summary, candidate statuses, pinned conditions and necessary acceptance/reproduction evidence; verify that raw outputs remained available through required gates and that no unapproved numeric capacity threshold or mandatory external storage was added.
- RESULT-003: Method: pytest — Reject invalid index location or duplicate execution record.
- RESULT-004: Method: pytest — Reject missing/invalid fields or non-list datasets.
- RESULT-004: Method: manual-review — Compare the indexed Dataset and Snapshot entries with actual execution inputs; permit an empty list only when execution used no Dataset.
- RESULT-005: Method: pytest — Reject malformed hash or unsafe asset path.
- RESULT-006: Method: pytest — Reject invalid, missing or unreachable commit and unresolved asset/Snapshot paths; accept pinned historical paths after rename.
- RESULT-007: Method: pytest — Reject edited bytes or removed historical index; accept a new uniquely identified correction.
- RESULT-007: Method: gherkin — Reject historical index edit and removal; accept a correction with a new execution ID and unchanged original index.
- RESULT-008: Method: manual-review — Verify workflow execution, complete-output integrity, research analysis, independent reproduction and saved-result integrity before formal registration; distinguish engineering acceptance from research outcome.
- RESULT-009: Method: pytest — Accept a valid compact version-2 record, verify its canonical result hash, and reject missing result content, invalid scope or a mismatched hash while accepting unchanged legacy records.
- RESULT-009: Method: manual-review — Compare a Study's saved fields with its fixed Experiment definition and verify that conclusions and candidate/failure records are sufficient to understand and reproduce the research.
- RESULT-010: Method: pytest — Verify complete member key-set/hash records and reject unverified or ambiguous dispositions and any discarded output marked retrievable.
- RESULT-010: Method: manual-review — Compare the recorded output members and hashes with the original validated manifest, inspect disposal timing against required analysis/reproduction gates, and verify that retained items can actually be retrieved.

Criteria are acceptance obligations, not claims of execution. Historical migration checks and gaps are retained in the [contract index](../../docs/asset-contract.md#historical-provenance). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) provides operating guidance. The [contract index](../../docs/asset-contract.md) links the authoritative domain Specs; source mappings are historical evidence, not a second authority or registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No storage provider or archive format is prescribed, and no private storage identifier is committed. Permanent retention is selective under RESULT-002 and the frozen Study contract; raw outputs may be discarded only after all applicable verification, research analysis and independent reproduction gates.
