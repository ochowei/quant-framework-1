# Specification Standard

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Define a minimal, consistent specification format and verification traceability for specification-driven development and reproducible research. This standard is itself a Repository Spec.

## Scope

New and changed Repository, Asset and Experiment Specs, acceptance design, paths, references, lifecycle and evidence semantics. The specification set is the Markdown files under the permitted Spec directories in the path table, not unrelated READMEs, historical docs or Feature files. Repository requirements govern shared behavior; Asset Specs specialize individual assets; Experiment Specs define a particular method and execution requirements. Experiment Definition can share a document with its Spec or use versioned code and configuration; no mandatory new YAML format.

Informative conventions below explain the identified requirements. Formal requirement IDs are the headings in Requirements, not citations to prior design decisions. No implementation tool is selected by this document.

## Requirements

### SPEC-001 — Specification classification

Every Spec MUST identify its category (Repository, Asset or Experiment) and the scope it governs.

### SPEC-002 — Standard structure

Each Spec MUST include Objective, Scope, Requirements and Acceptance Criteria sections; include Dependencies and Non-goals when relevant. When a Spec changes, all affected sections MUST remain semantically consistent under ARCH-031.

### SPEC-003 — Normative requirements

Normative statements MUST appear under Requirements as identified requirement definitions; distinguish informative rationale and examples from normative text.

### SPEC-004 — Atomic information

A Requirement MUST have one principal purpose, an independently understandable condition and an identifiable acceptance basis; split independently changeable or verifiable obligations at the smallest reasonable unit.

### SPEC-005 — Normative vocabulary

Requirements MUST use MUST, MUST NOT, SHOULD, SHOULD NOT or MAY to express obligation strength. A deviation from SHOULD or SHOULD NOT requires a documented reason.

### SPEC-006 — Minimum sufficient specification

Specs SHOULD follow SRP, extension without unnecessary modification, substitutability, interface segregation and dependency on contracts as design guidance; retain necessary methodological constraints and avoid unnecessary implementation details or rigid length limits.

### SPEC-007 — Authority and reuse

Status: RETIRED

Reason: Split independently verifiable obligations under the approved SEM-04 migration; original obligations preserved in the replacements.

Replaced-by: SPEC-027, SPEC-028

### SPEC-008 — Stable identifier format

A Requirement MUST use a stable repository-wide ID in the form DOMAIN-NUMBER, as defined in the syntax conventions below.

### SPEC-009 — Unique definitions

Each Requirement ID MUST have at most one definition in the repository specification set, including retired IDs; references and informative examples are not definitions.

### SPEC-010 — Identity preservation

A Requirement ID MUST remain unchanged across file moves, ordering and compatible revisions; never reassign a retired ID.

### SPEC-011 — Requirement lifecycle

Retirement, split or merger MUST preserve the original ID, reason and applicable replacement links; dependent references must be reviewed and updated before acceptance.

### SPEC-012 — Specification versions

Git commit MUST be the primary specification version; explicit versions are permitted when a separate compatibility or provenance boundary requires them.

### SPEC-013 — English repository content

New formal repository specs, requirements, features, step definitions, code, comments and operating instructions MUST use English; external design and research documents may use other languages.

### SPEC-014 — Hybrid paths

New specification and verification artifacts MUST follow the hybrid paths below; Framework environments remain independent, and complex Libs may co-locate when necessary.

### SPEC-015 — Minimal layout

Unused optional directories MUST NOT be required or created merely for layout symmetry.

### SPEC-016 — File naming

New Spec and Feature names MUST use kebab-case; new Python module names use snake_case and tests use test_ prefixes. Preserve existing legal asset IDs and historical filenames.

### SPEC-017 — Gherkin organization

Applicable Gherkin acceptance MUST describe a domain capability and independent observable Scenario behavior using meaningful names; use Scenario Outline for repeated inputs and Rule/Background only where helpful.

### SPEC-018 — Acceptance criteria

Every applicable mandatory Requirement MUST have an explicit appropriate acceptance criterion or criteria, using the syntax below. Multiple independent criteria must be retained.

### SPEC-019 — Scenario references

Formal Gherkin Scenario verification MUST reference Requirement IDs using tags. Effective Feature/Rule inherited tags count only when resolved by the selected tool.

### SPEC-020 — Direct pytest references

Direct pytest tests used as formal Requirement verification MUST use the requirement marker below; ordinary internal tests need not be marked. Derived BDD tests use their effective Scenario tags without redundant manual marks.

### SPEC-021 — Non-test acceptance

Non-test verification MUST declare its method in Acceptance Criteria and preserve actual evidence, including reviewer and basis when manual review is required.

### SPEC-022 — Generated traceability

The requirement-to-verification index MUST be derived from versioned Specs and verification references; do not maintain a separate hand-edited central Requirement registry.

### SPEC-023 — Verification status

Evidence MUST use the distinct verification status semantics below and MUST NOT report missing, blocked, skipped or unverified required verification as PASS.

### SPEC-024 — Coverage accounting

Traceability, execution and verification pass metrics MUST use explicit scope, applicable requirements and denominators as defined below; traceability alone is not executed or passing coverage.

### SPEC-025 — Audit boundary

Automated checks MUST distinguish structure and reference validity from semantic sufficiency, actual execution and methodological validity.

### SPEC-026 — Migration authority

Until authorized final cutover, the existing AGENTS.md and asset contract MUST remain effective; candidate requirements may be validated without claiming early effectiveness. After the authorized cutover merge, Specs are the normative authority; AGENTS.md and Skills guide operation and the former asset contract is an index to Specs and historical provenance. Preserve the legacy obligations and approved exceptions.

### SPEC-027 — Shared normative authority

Specs MUST reference shared requirements by stable ID rather than duplicate authority.

### SPEC-028 — Normative dependency acyclicity

Normative spec dependencies MUST NOT form cycles.

### Syntax conventions (informative elaboration of SPEC-002, SPEC-008–SPEC-012, SPEC-018–SPEC-022)

Use one H1 document title, the six named sections as H2 when applicable, and direct H3 definitions inside Requirements:

```markdown
### EXAMPLE-001 — Observable capability

The asset MUST provide the specified observable behavior.
```

The literal definition heading is `### ID — Nonempty title`, at column zero with a single ASCII space on each side of the em dash. ID is uppercase ASCII domain letters followed by optional uppercase letters/digits, then hyphen and a positive decimal number padded to at least three digits (001–999, 1000 and onward; no extra leading zeros). Domain labels organize requirements without deriving identity from filenames. Do not treat headings in fenced code, examples, blockquotes, or other sections as definitions. A normal definition is active for traceability by default. Candidate-file status affects effective authority, not whether candidate definitions are audited for uniqueness.

For retirement, retain the definition heading in the specification set and put `Status: RETIRED` immediately after it (ignoring blank lines), with a nonempty `Reason:` and, where applicable, `Replaced-by: ID, ID` in the body. Retired entries preserve historical identity, are not active obligations, and are excluded from active verification coverage; replacement links are historical references. Split or merge retains original IDs as retired where superseded, assigns new IDs where needed and records replacements. No replacement is required for a legitimately removed requirement if the reason explains why. Review active references before retirement; keep history and never reuse IDs.

Each criterion appears under Acceptance Criteria as a list item at column zero, in the form `- ID: Method: method-token — Nonempty criterion`. Supported tokens: `gherkin`, `pytest`, `static-audit`, `data-validation`, `reproduction`, `manual-review`. Unit, property and integration pytest tests use the pytest method. Repeat the item for distinct criteria and methods under the same ID. The criterion text and exact Spec commit identify the acceptance condition without a second central registry. In evidence, identify the criterion and actual Scenario, test node, audit, reproduction run or review; for multiple criteria on one ID, identify which each piece of evidence covers. Other requirement references are not additional definitions.

```markdown
- EXAMPLE-001: Method: gherkin — Accept a valid input.
- EXAMPLE-001: Method: pytest — Reject an invalid boundary value.
- EXAMPLE-001: Method: manual-review — Verify the source's availability evidence.
```

```gherkin
Feature: Input validation
  @EXAMPLE-001
  Scenario: Accept valid input
    Given a valid input
    When the asset processes it
    Then the result satisfies the contract
```

```python
@pytest.mark.requirement("EXAMPLE-001")
def test_invalid_boundary(): ...
```

These examples are illustrative, not real requirement definitions or tests. Gherkin steps describe observable behavior; step definitions implement test operations. Multiple IDs may be tagged or passed to the marker. Feature and Rule inheritance must be verified by the selected tool. Use positive, negative and boundary cases according to risk, and no dependencies on other Scenario outcomes. Avoid universal steps and duplicating identical verification across layers. Ordinary internal tests need no requirement marker.

### Artifact locations (informative elaboration of SPEC-014–SPEC-016)

| Artifact | Location |
| --- | --- |
| Repository architecture and standard | specs/architecture.md; specs/specification-standard.md |
| Domain Repository Spec | specs/repository/ |
| Framework Spec, Feature, Test | frameworks/<id>/specs/; frameworks/<id>/features/; frameworks/<id>/tests/ |
| Dataset Spec | datasets/<id>/specs/ |
| Simple Lib Spec, Feature, Test | specs/libs/; features/libs/; tests/libs/ |
| Script Spec, Feature, Test | specs/scripts/; features/scripts/; tests/scripts/ |
| Experiment Spec, Feature, Test | specs/experiments/; features/experiments/; tests/experiments/ |
| Shared Repository and Dataset features | features/repository/; features/datasets/ |
| Shared test implementation and step definitions | tests/ |
| Complex Lib | libs/<package>/specs/, features/, tests/ within the Lib when justified |
| Result index and local outputs | outputs/index/<execution-id>.yaml; outputs/local/<asset>/<execution-id>/ |
| Operating guidance | AGENTS.md; .agents/skills/<skill>/SKILL.md |
| Informative and historical documentation | docs/ |

The two optional root directories are specs/ and features/. They must be actual directories if represented in the candidate tree; unrelated root entries remain prohibited. Existing root pytest collection is tests/; Framework tests run in their own locked environments. Verify actual collection of applicable co-located Lib tests, Gherkin and step definitions; directory placement alone is not collection evidence. No empty directories are required, no root experiments/ and no fifth asset type. New kebab-case names use lowercase words separated by hyphens. Existing stable asset IDs follow ASSET-003.

### Evidence semantics (informative elaboration of SPEC-023–SPEC-025)

| Status | Meaning |
| --- | --- |
| PASS | Required verification actually executed and its criterion met |
| FAIL | Verification executed and its criterion not met |
| BLOCKED | Required precondition or dependency unavailable |
| NOT_RUN | Applicable verification not executed |
| UNVERIFIED | Evidence insufficient to determine conformance |
| NOT_APPLICABLE | Not applicable for documented and reviewed reason |

These are verification statuses, not research outcomes, stage statuses or a replacement for existing Snapshot validation enums. Evidence records applicable requirement/criterion, exact candidate or pinned commit, actual verification identifier/method, command or review procedure, environment where relevant, observed result/status, evidence location and limitations. An unavailable source is not an excuse to omit a required check. Manual review records actual reviewer and basis.

Coverage uses a declared version, scope and evidence set. Let A be all applicable active mandatory Requirements (MUST or MUST NOT), including scoped migration candidates if explicitly auditing a candidate. Exclude retired, advisory-only and reviewed non-applicable requirements with recorded reason. Do not exclude a required check just because it is blocked, skipped or unverified. Let T be the subset of A with all required criteria mapped to appropriate verification; E the subset of A for which all required applicable criteria actually executed with determinate PASS or FAIL; V the subset of E with every required applicable criterion PASS.

| Metric | Numerator / denominator |
| --- | --- |
| Traceability Coverage | T / A |
| Execution Coverage | E / A |
| Verified Requirements | V / A |
| Verification Pass Rate among executed requirements | V / E |

Report counts and denominator, multiply by 100 for percentages. A zero denominator is not applicable (not 100%). Failed checks can count in E but never V. Missing or inconclusive evidence cannot count in V. A static mapping does not establish criterion sufficiency or execution; a Python code coverage percentage is different. IP-07 migration acceptance requires 100% traceability for applicable mandatory requirements, passing applicable automated checks, actual representative capability and reproduction evidence, preservation of necessary contracts and history, and human approval of the cutover. Individual incomplete or unverified evidence remains reported as such; migration capability acceptance is not V=A or a declaration that all individual requirements passed. Actual future work remains subject to all applicable acceptance obligations.

## Acceptance Criteria

- SPEC-001: Method: manual-review — Check category and scope against architecture authority.
- SPEC-002: Method: manual-review — Check applicable headings and scope; both foundation files use all six. For a changed Spec, review all affected sections against the changed requirements, behavior and acceptance basis under ARCH-031.
- SPEC-003: Method: manual-review — Inspect heading, normative content and examples; examples must not introduce obligations.
- SPEC-004: Method: manual-review — Review requirement boundaries and acceptance conditions without splitting necessary context.
- SPEC-005: Method: manual-review — Review the force of each requirement and any justified deviations.
- SPEC-006: Method: manual-review — Review responsibilities, dependencies, constraints and sufficient detail for correct implementation and acceptance.
- SPEC-027: Method: manual-review — Inspect shared normative obligations, their authoritative definitions and active cross-references; confirm each shared obligation uses the stable ID without duplicated authority.
- SPEC-028: Method: manual-review — Inspect the actual normative dependency graph for cycles; distinguish normative dependencies from informative or historical references.
- SPEC-008: Method: static-audit — Check identifier grammar, exact case and definition headings; implementation of this audit is deferred to D/E.
- SPEC-009: Method: static-audit — Check duplicates across registered specification paths, including duplicate retired identities; later D/E tests validate this rule.
- SPEC-010: Method: manual-review — Compare with pinned Git history; ensure identity-preserving edits and no retired ID reuse.
- SPEC-011: Method: manual-review — Review retirement records and affected references against earlier Git revisions; no silent deletion or reuse.
- SPEC-012: Method: manual-review — Verify the exact reviewed commit and any necessary explicit version.
- SPEC-013: Method: manual-review — Review language of newly authored material; do not rewrite historical files solely for translation.
- SPEC-014: Method: pytest — Validate optional allowed root paths and illegal root file cases; collection and co-located asset verification remain later work.
- SPEC-015: Method: pytest — Confirm a repository without the new optional roots remains valid.
- SPEC-016: Method: manual-review — Review new filenames and verify no unnecessary historical rename.
- SPEC-017: Method: manual-review — Review positive, negative and boundary behavior, determinism where applicable, and absence of incidental implementation steps.
- SPEC-018: Method: manual-review — Review criterion completeness and whether selected methods can establish the stated condition.
- SPEC-019: Method: manual-review — Review Scenario tags and later verify resolved mappings, collection and execution in D/E.
- SPEC-020: Method: manual-review — Review mapping conventions and later validate marker/tag integration using actual collected tests.
- SPEC-021: Method: manual-review — Inspect criterion and execution evidence; mapping or a reviewer placeholder is not evidence of acceptance.
- SPEC-021: Method: gherkin — Accept an exact reviewed synthetic evidence bundle and reject a bundle whose member hash differs.
- SPEC-022: Method: static-audit — Validate generated mapping and unknown references with positive and negative cases in E.
- SPEC-023: Method: manual-review — Review status and underlying evidence; verify the report does not convert skipped or absent work into success.
- SPEC-023: Method: gherkin — Retain actual verification status; reject invalid evidence and do not hide a required failing test with reviewed inapplicability.
- SPEC-024: Method: manual-review — Independently calculate metrics from sample evidence and compare counts; automated reporting belongs to E.
- SPEC-024: Method: gherkin — Report verified coverage for an exact reviewed fixture and retain the denominator and failing test for a mixed applicable requirement.
- SPEC-025: Method: manual-review — Inspect audit outputs and limitations; review evidence and semantic completeness separately.
- SPEC-026: Method: manual-review — Compare legacy requirements, candidate specs and migration status; confirm no premature authority change.

The parser, traceability audit, marker registration and behavior verification are implemented; their actual execution evidence and limitations determine verification status.

## Dependencies

- [Repository Architecture Specification](architecture.md) provides informative design context; its authority and high-level obligations are referenced rather than redefined here. The architecture points to this standard for artifact and syntax details; the informational reference here is not a normative dependency back to it.
- [AGENTS.md](../AGENTS.md) provides operating guidance; the [contract index](../docs/asset-contract.md) links domain Specs and historical provenance.
- Approved decisions D03–D07, S1–S5, G01–G04 and G07 (2026-12-07); no private design locator is stored in Git.

## Non-goals

No hand-maintained global ID registry, universal Gherkin requirement, mandatory third-party BDD tool, extra experiment asset, forced rewrite of existing files or historical evidence, and no requirement for every internal test to have a Requirement ID.
