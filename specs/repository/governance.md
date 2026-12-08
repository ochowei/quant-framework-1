# Repository governance and lifecycle

Spec category: Repository

Migration status: MIGRATION_CANDIDATE (not final cutover)

## Objective

Preserve authorization, publication safeguards and existing operating guidance while preparing the later Skill integration.

## Scope

Human authority, formal PRs, agent operating scope, asset lifecycle, privacy/licensing and plan governance. ARCH-025–029 define high-level authority.

## Requirements

### GOV-001 — Minimal repository

Keep the repository small; MUST NOT add a research-management platform, registry service or mandatory project CLI without explicit approval.

### GOV-002 — Change authorization

Formal repository changes MUST follow ARCH-026; read-only work needs no PR. If unable to submit a required PR, report the blocker. Do not force-push or change repository visibility or agreed architecture without explicit approval. Asset deletion remains subject to ASSET-028.

### GOV-003 — Pre-change inspection

Before asset changes, MUST read applicable authority, inspect current tree, relevant references and Git status, and preserve unrelated changes.

### GOV-004 — Skill routing

Agents MUST use the applicable repo-local Framework, Dataset, Lib or Script maintenance Skill for asset changes; audit-repo performs read-only compliance review. Asset changes MUST be limited to requested assets.

### GOV-005 — Publication safeguards

MUST NOT commit secrets, credentials, restricted data, personal note links, private storage identifiers or private research content to a public repository.

### GOV-006 — Licensing and access

Before committing or sharing data/files MUST check applicable licensing and access permissions.

### GOV-007 — External modifications

MUST NOT modify external documents or delete external stored files without authorization; report external references needing manual updates.

### GOV-008 — Plan authority

The existing manage-implementation-plan Skill remains the authoritative complete versioned plan-document standard; MUST preserve its content and follow it when creating, updating, reviewing, restructuring or tracking implementation plans. External drafts/backups are not execution prerequisites.

### GOV-009 — Plan authorization boundary

Plan maintenance MUST NOT authorize plan execution, expansion of scope or changes to acceptance criteria. Preserve four core asset types and existing asset maintenance Skills.

### GOV-010 — Governance transition

Migration MUST preserve effective legacy authority per SPEC-026 without removing or weakening legacy rules. Final switch requires completed mapping, necessary evidence and human acceptance.

## Acceptance Criteria

- GOV-001: Method: manual-review — Review architecture changes and explicit approval for any excluded platform expansion.
- GOV-002: Method: manual-review — Review PR, authorization, history and reported blockers.
- GOV-003: Method: manual-review — Review task preparation, affected paths and preserved unrelated work.
- GOV-004: Method: manual-review — Inspect skill selection and scoped task evidence.
- GOV-005: Method: manual-review — Inspect publication candidate and separate private-link/security findings without exposing private content.
- GOV-006: Method: manual-review — Review source licensing and visibility evidence before publication.
- GOV-007: Method: manual-review — Review actual external changes and approval; retain unmodified external history.
- GOV-008: Method: manual-review — Compare Skill blob with baseline; inspect plan against its three-part and six-field standard.
- GOV-009: Method: manual-review — Review user approval and any scope decision before execution.
- GOV-010: Method: manual-review — Inspect migration map, unresolved gaps, final acceptance and authority status.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) and [asset contract](../../docs/asset-contract.md) remain effective during migration. Source mappings are maintained as historical migration evidence, not as a new requirement registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No premature authority cutover.
