# Repository Architecture Specification

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Reproduce quantitative trading research methods described in papers and other external material, and enable extensions. Build executable research capability rather than a research-report platform. Use independent, composable assets, specification-driven development, appropriate verification and reproducible execution evidence.

## Scope

Inputs include external methods, data requirements, execution conditions and evaluation rules. Outputs include executable code, predictions and trade records where applicable, performance/statistical metrics and reproduction evidence. Repository work covers acquisition, processing, method implementation, experiments, evaluation, reproduction and extension. Literature analysis, question formulation, interpretation and report writing remain external.

Quality goals: correctness, reproducibility, reusability, composability, extensibility, traceability, verifiability and independence.

Contract defines requirements and acceptance. Asset provides research resources or program capability. Experiment Definition describes intended execution; Experiment Run is an actual instance, and Result belongs to that instance. These are logical concepts, not mandatory additional directories, services or asset types.

## Requirements

### ARCH-001 — Repository purpose

The repository MUST provide executable capabilities for acquiring and processing data, implementing quantitative research methods, executing and evaluating experiments, reproducing results, and extending methods.

### ARCH-002 — Core asset types

The repository MUST retain exactly four core asset types: Dataset, Lib, Framework and Script.

### ARCH-003 — Dataset responsibility

A Dataset MUST define data semantics, source and provenance separately from its immutable Snapshot content.

### ARCH-004 — Lib responsibility

A Lib MUST expose reusable program capabilities through a clear interface.

### ARCH-005 — Framework independence

A Framework MUST be an independently usable research package with its own applicable dependencies, tests, configuration and entry point. A Framework MUST NOT be a placeholder framework engine.

### ARCH-006 — Script responsibility

A Script MUST represent a single executable Python source file for a particular task or asset coordination.

### ARCH-007 — Incremental reuse

Assets SHOULD reuse suitable existing capabilities and extract shared code only when actual reuse justifies it; classification follows responsibility, not paper origin or a compulsory promotion sequence.

### ARCH-008 — Dependency direction

Assets MUST comply with the code, data and execution dependency directions in the following table. A permitted dependency is not required.

| User | Dataset | Lib | Framework | Script |
| --- | --- | --- | --- | --- |
| Dataset | Data lineage only | No execution responsibility | No | No |
| Lib | Contracted data values, not dependency on a concrete Dataset | Yes, acyclic | No | No |
| Framework | Yes | Yes | No direct cross-Framework dependency | No |
| Script | Yes | Yes | Yes, through explicit interfaces | No direct import; explicit execution coordination permitted |

Code imports, data lineage and execution coordination are distinct. Across conflicting environments, coordination uses separate processes and explicit input/output contracts; direct cross-Framework dependencies remain prohibited.

### ARCH-009 — Acyclic code dependencies

Code dependencies between distinct assets MUST NOT form cycles.

### ARCH-010 — Public interfaces

Assets SHOULD compose via explicit public contracts rather than internal implementation details; substitution must preserve required research-method constraints.

### ARCH-011 — Contract authority

Each formal requirement MUST have one authoritative definition within its scope. Repository, Asset and Experiment Specs have distinct responsibilities; lower-level specs MUST NOT weaken upper-level mandatory requirements.

| Spec category | Authority |
| --- | --- |
| Repository | Global architecture, shared asset, execution and integrity contracts |
| Asset | Public capability, input/output and behavior of an individual asset |
| Experiment | Method, execution behavior and verification conditions of a specific experiment |

These categories can evolve independently. Experiment Spec and Experiment Definition may share a technical document; the former defines correct behavior, the latter selects actual assets and parameters.

### ARCH-012 — Experiment definition

An Experiment Definition MUST identify the actual assets and execution conditions independently of any particular execution.

### ARCH-013 — Run identity

Every formal Experiment Run MUST have a unique identity, including repeated executions of the same definition.

### ARCH-014 — Result integrity

A formal Result MUST belong to its actual Run and MUST NOT overwrite earlier formal results.

### ARCH-015 — Pinned execution

Formal experiments MUST pin the actual code, assets, data Snapshots, parameters, commands, environment, applicable seeds and verification rules needed to reproduce execution.

### ARCH-016 — Verification targets

Repository, Asset, Experiment and Reproduction verification MUST be distinguished by what they establish.

### ARCH-017 — Evidence-based verification

Formal verification MUST have an applicable acceptance basis and evidence of actual execution. Verification status MUST be distinct from research outcome.

### ARCH-018 — Applicable behavior verification

Applicable observable behavior MUST have executable Gherkin acceptance scenarios; other requirements use appropriate direct tests, audit, data validation, reproduction or manual review as defined in the specification standard.

### ARCH-019 — Independent lifecycles

Contract, Asset and Experiment lifecycles MUST support independent evolution and reuse without requiring unrelated development.

Contract lifecycle: requirements → specification → acceptance design → review/approval. Asset lifecycle: applicable contract → verification design → implementation and acceptance. Experiment lifecycle: Spec/Definition → readiness/pre-execution → Run → post-execution → preservation → delivery/reproduction. Compatible assets can be reused. The four experiment gates are logical verification checkpoints, not four mandatory workflows.

### ARCH-020 — Spec-driven behavior development

New or corrected testable program behavior MUST follow SDD, applicable BDD and TDD; defect corrections include regression tests. Pure refactoring may reuse unchanged contracts and tests. Commit-based development MUST preserve the actual specification-first and test-first sequence for applicable changes after the governance transition. VER-011 and VER-020 in the Verification Spec elaborate evidence, applicability, activation and history preservation.

### ARCH-021 — Exploration and formal execution

Exploration MUST be distinguished from formal research; a formal run requires fixed conditions, a new execution and applicable verification, including controls for prior data use and overfitting.

### ARCH-022 — Experiment evidence preservation

Formal runs MUST preserve a minimally sufficient result and provenance record for subsequent verification and independent reproduction. Complete original outputs MUST remain available until their integrity checks, applicable research analysis and required independent reproduction are complete; they MAY then be discarded under the predeclared retention plan when their necessary evidence is captured in the immutable Result record.

### ARCH-023 — Research integrity

Research-method fidelity, data integrity and reproducibility MUST be evaluated independently of engineering correctness and hypothesis outcome.

### ARCH-024 — Acceptance independence

Acceptance requirements MUST NOT be weakened or changed after observing results merely to obtain a favorable research outcome.

### ARCH-025 — Human authority

Agents MUST operate within authorized scope; changes to public contracts, architecture or responsibility boundaries require impact assessment and human approval.

Authority rests with humans and authorized decisions; Contract with Specs; Execution with Coding Agents, AGENTS.md, Skills and approved plans; Enforcement with Tests, Audit, CI, PR review and evidence.

### ARCH-026 — Formal change governance

Every formal repository change MUST use a branch and PR with human review and approval; agents MUST NOT directly commit to main or merge automatically.

### ARCH-027 — Agent operating guidance

AGENTS.md and Skills MUST guide operation and refer to the authoritative Specs without duplicating their normative requirements.

### ARCH-028 — Enforcement

Objectively verifiable mandatory requirements SHOULD be automated with Tests, Audit and CI; retain manual review where automation does not establish semantic or real-world validity.

### ARCH-029 — Historical and sensitive information protection

Formal historical data, results, evidence, licensing and sensitive information MUST be protected in accordance with the effective repository contracts.

### ARCH-030 — Hybrid specification layout

The repository MUST permit the specification, feature and test locations defined by the specification standard without requiring unused directories.

### ARCH-031 — Semantic consistency

When changing a system capability, behavior, responsibility, interface or contract, maintainers MUST identify affected current specifications, implementation, verification definitions, metadata, documentation and references, and reconcile necessary changes within the authorized scope before acceptance. Semantic consistency MUST be reviewed separately from automated verification, while preserving authoritative definitions and protected historical records.

## Acceptance Criteria

- ARCH-001: Method: manual-review — Confirm each capability is within the repository charter and that research methods can be delivered as executable assets without a report-management system.
- ARCH-002: Method: static-audit — Confirm the four asset roots and no unauthorized fifth core asset type.
- ARCH-003: Method: manual-review — Review the Dataset and Snapshot contracts for distinct definition, versions and content identity.
- ARCH-004: Method: manual-review — Review a Lib's purpose, interface and callers; reusable algorithms and calculations are not independent experiment runs.
- ARCH-005: Method: manual-review — Inspect the Framework contract and actual research purpose to reject placeholder engines and, where registered, independently validate its environment and applicable entry point.
- ARCH-006: Method: static-audit — Validate Script structure under the asset contract.
- ARCH-006: Method: manual-review — Review actual Script task or coordination responsibility and runnable execution interface under ASSET-016 and ASSET-017.
- ARCH-007: Method: manual-review — Review changes for unjustified abstraction, duplicate capability or inappropriate classification.
- ARCH-008: Method: static-audit — Check recognized code dependencies against the direction rules.
- ARCH-008: Method: manual-review — Inspect actual dynamic dependencies, data lineage, process coordination, public interfaces and separation of conflicting environments under the direction rules.
- ARCH-009: Method: static-audit — Reject recognized cross-asset cycles.
- ARCH-009: Method: manual-review — Inspect actual dynamic code dependency paths for cross-asset cycles beyond static checker coverage.
- ARCH-010: Method: manual-review — Review interfaces and method-specific restrictions before reuse or substitution.
- ARCH-011: Method: manual-review — Review authority and conflicts using the specification standard and the migration map.
- ARCH-012: Method: manual-review — Review the definition for method, asset selection and execution parameters; distinguish it from evidence of a run.
- ARCH-013: Method: static-audit — Review unique execution IDs and formal result index references.
- ARCH-014: Method: static-audit — Verify historical result indexes and new execution identities under Change Audit.
- ARCH-014: Method: manual-review — Compare actual Run identity with preserved Result bytes and verified history under the Result contract; confirm earlier formal results remain intact.
- ARCH-015: Method: manual-review — Inspect a formal execution record against its definition, pinned references and evidence.
- ARCH-016: Method: manual-review — Review evidence for repository compliance, asset behavior, methodological execution and independent reproduction separately.
- ARCH-017: Method: manual-review — Inspect execution records for the acceptance basis, explicit verification status, actual evidence and limitations; verify research outcome is distinct from verification status and absence of evidence cannot imply PASS.
- ARCH-018: Method: manual-review — Review the verification strategy and confirm applicable behavior scenarios are collected and executed once tooling is integrated.
- ARCH-019: Method: manual-review — Inspect a change or experiment workflow for independent scope, contract resolution and reusable assets.
- ARCH-020: Method: manual-review — Review a real development change for specification-first acceptance, genuine Red/Green evidence and applicable preserved development history under VER-011 and VER-020; characterize existing behavior rather than inventing Red.
- ARCH-021: Method: manual-review — Review an exploration-to-formal transition for fixed conditions and independent validation appropriate to the research.
- ARCH-022: Method: reproduction — Re-execute a fixed formal experiment independently and compare under its predefined acceptance conditions.
- ARCH-022: Method: manual-review — Review actual Run and result preservation, retrieval and integrity evidence under RESULT-002 and RESULT-007; reproduction alone does not establish preservation.
- ARCH-023: Method: manual-review — Confirm applicable point-in-time, survivorship, leakage, selection, costs and baseline controls; do not equate test success with strategy efficacy.
- ARCH-024: Method: manual-review — Review versioned acceptance rules and changes against prior decisions and actual evidence.
- ARCH-025: Method: manual-review — Review scope decisions and approval history; distinguish a plan from execution authorization.
- ARCH-026: Method: manual-review — Verify actual PR, review, merge and main CI evidence; report missing authorization or controls.
- ARCH-027: Method: manual-review — Review eight Skill responsibilities and routing at migration acceptance; preserve the existing authoritative plan-document standard.
- ARCH-028: Method: manual-review — Inspect enforcement coverage and known limits; ensure an automated green result is not treated as proof of unverified research properties.
- ARCH-029: Method: manual-review — Review history checks, original evidence access and security/licensing review without publishing private storage details.
- ARCH-030: Method: pytest — Verify both optional root directories are accepted, files at those roots rejected, and pre-existing root restrictions preserved; later verify applicable asset-local collection.

- ARCH-031: Method: manual-review — Compare the change with affected current contracts, implementation, verification, metadata, documentation and references; confirm necessary reconciliation, preserved authority and history, and explicit disposition of unresolved findings.

These criteria define acceptance obligations, not test results. Consult actual evidence and report any unverified condition honestly.

## Dependencies

- [Specification Standard](specification-standard.md) defines writing, IDs, verification references and artifact paths.
- [Agent instructions](../AGENTS.md) route operation under these Specs. The [contract index](../docs/asset-contract.md) links the authoritative domains and pinned legacy text; the [baseline inventory](https://github.com/ochowei/quant-framework-1/blob/3e5464c367fe27d8c33aecd580fec3cffba51473/docs/ip07a-contract-inventory.md) preserves migration provenance.
- Design provenance: approved Architecture Spec V0.1 and confirmed decisions D01–D14, S1–S6, G01–G07 (2026-12-07). Decision labels are provenance only, not Requirement IDs.

## Non-goals

No report/knowledge-base management, fifth core asset type, central registry or orchestration service, compulsory project CLI, prescriptive universal BDD tool, storage provider or experiment engine. Do not rewrite formal research history. Do not require a uniform model, trading strategy or benchmark.
