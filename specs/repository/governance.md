# Repository governance and lifecycle

Spec category: Repository

Authority status: EFFECTIVE on main after the authorized IP-07G cutover merge.

## Objective

Preserve authorization, publication safeguards and operating guidance.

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

### GOV-011 — Durable repository content

Repository deliverables MUST have a durable engineering, operational or research-reproducibility purpose to remain on main. Keep formal Specs, reusable code, tests, operational documentation and protected research records in their applicable locations; name new reusable files by purpose rather than implementation-plan phase. Preserve existing protected identities. Store plan progress, decisions and temporary execution evidence in the authorized plan, PR, CI artifacts or appropriate external storage; retain necessary evidence at a durable, accessible location. Temporary remote execution tooling may live on a working branch without merging it into main.

### GOV-012 — Deliverable disposition at completion

Before submitting a formal PR and closing an implementation plan, MUST review added or affected files for temporary or obsolete deliverables. Remove them from the proposed current tree, consolidate them, or document their continuing purpose and any necessary exception. Preserve required evidence, update affected references, verify applicable behavior and follow all existing authorization and history-protection requirements. Do not delete protected records or rewrite history for cleanup.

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
- GOV-011: Method: manual-review — Inspect the proposed deliverables and their purpose, naming, authorized storage and evidence retrievability; distinguish protected records from temporary work.
- GOV-012: Method: manual-review — Review the PR and plan completion disposition, affected references and actual applicable verification; confirm necessary history and evidence are preserved.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) provides operating guidance. The [contract index](../../docs/asset-contract.md) links the authoritative domain Specs; source mappings are historical evidence, not a second authority or registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records.
