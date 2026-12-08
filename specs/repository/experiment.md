# Formal experiment integrity

Spec category: Repository

Migration status: MIGRATION_CANDIDATE (not final cutover)

## Objective

Apply research-specific controls while separating engineering conformance from empirical results.

## Scope

Formal and exploratory experiments, research-method fidelity, actual timing, evaluation and reproduction. ARCH-012–024 cover the architecture-level lifecycle.

## Requirements

### EXP-001 — Fixed definition

Status: RETIRED

Reason: Split independently verifiable obligations under the approved SEM-04 migration; original obligations preserved in the replacements.

Replaced-by: EXP-011, EXP-012, EXP-013

### EXP-002 — Information boundary

For studies that depend on information timing, MUST establish actual point-in-time availability and prohibit use of information available only after the decision timestamp.

### EXP-003 — Historical universe

When relevant, MUST use a historically appropriate research universe and address survivorship bias.

### EXP-004 — Data partition

For applicable model or strategy selection, MUST distinguish training/in-sample, validation and out-of-sample periods; predefine split, feature/label boundaries and suitable time-series validation, including purging/embargo where needed. Do not repeatedly select on the final test set.

### EXP-005 — Complete search record

Formal experiment records MUST preserve the full searched candidate set, parameter search range and failed runs rather than only selected winners.

### EXP-006 — Comparable evaluation

When a study compares performance, MUST define its Baseline, metrics, evaluation period, initial capital, distributions, cash yield, leverage/exposure and relevant differences so comparisons are fair or differences disclosed.

### EXP-007 — Execution assumptions

When applicable, MUST define transaction costs, slippage, decision/execution times and feasible prices in the experiment definition.

### EXP-008 — Bias limitations

MUST report unresolved applicable look-ahead, survivorship, leakage, selection, overfitting, multiple-testing or execution bias concerns; presence of a check does not establish absence of bias.

### EXP-009 — Reproduction conditions

Before formal verification, MUST define exact equality or justified numeric/statistical tolerances, applicable seeds and conditions for nondeterminism; preserve original results and run reproduction independently under pinned conditions.

### EXP-010 — No live trading in verification

Verification MUST NOT perform live trading operations.

### EXP-011 — Fixed pre-execution definition

Before formal execution, MUST establish the intended method, actual asset and Snapshot selection, parameter/search space, evaluation and verification rules. Acceptance independence is governed by ARCH-024.

### EXP-012 — Actual Run provenance

A formal Run MUST record the actual pinned conditions under ARCH-015, including exact code SHA, actual assets and Snapshots, parameters, command, environment, applicable seeds, verification rules and result location. Preservation is governed by RESULT-002.

### EXP-013 — Execution independence

Formal execution MUST NOT depend on external notes or chat history.

## Acceptance Criteria

- EXP-011: Method: manual-review — Compare the dated fixed definition with the actual execution and verify that evaluation and verification standards were not changed after observing outcomes.
- EXP-012: Method: manual-review — Compare actual Run provenance and result location with the fixed definition, actual pinned inputs, commands, environment, parameters and applicable seeds and verification rules.
- EXP-013: Method: manual-review — Verify actual execution can be performed independently using the recorded inputs, versioned code and commands, without external notes or chat history.
- EXP-002: Method: data-validation — Inspect observation versus known-at times, publication/revision evidence and decision timing.
- EXP-003: Method: manual-review — Inspect dated constituents, delisting and selection criteria, and limitations.
- EXP-004: Method: manual-review — Review split, fitting and tuning boundaries and leakage controls.
- EXP-005: Method: manual-review — Compare preserved candidate search and unsuccessful results against the actual execution record.
- EXP-006: Method: manual-review — Compare strategy/baseline assumptions and formulas, including explicit limitations.
- EXP-007: Method: manual-review — Check trading model against documented costs, timing and execution assumptions.
- EXP-008: Method: manual-review — Review applicable bias controls, evidence and unresolved issues without assuming PASS.
- EXP-009: Method: reproduction — Compare an independently executed result using the predeclared criterion.
- EXP-010: Method: manual-review — Inspect verification execution path for absence of live order submission.

Criteria are acceptance obligations, not claims of execution. Existing checks and gaps are listed in the [migration map](../../docs/ip07c-contract-map.md). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) and [asset contract](../../docs/asset-contract.md) remain effective during migration. Source mappings are maintained as historical migration evidence, not as a new requirement registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records. No premature authority cutover.
