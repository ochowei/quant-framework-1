# Repository verification and audit

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Preserve the existing verifiable audit contract and its limitations while integrating the specification-driven model.

## Scope

Existing root/asset checks, selected candidate, Change Audit, CI, security-scan interface and evidence. Specification-level traceability is governed by the specification standard.

## Requirements

### VER-001 — Required root and allowance

The root MUST retain the current required files/directories and approved root allowlist. Allowed roots are AGENTS.md, README.md, pyproject.toml, uv.lock, .python-version, .gitignore, optional .env.example, .agents/, .github/, frameworks/, datasets/, libs/, scripts/, docs/, tests/, tools/, outputs/ and optional specs/ and features/ directories. A new root entry requires an approved contract update.

### VER-002 — Selected candidate paths

In Git, the checker MUST inspect Git index tracked paths and their working-tree contents, including staged additions; review and stage intended new files before running the audit. Explicit --root standalone trees are supported with local ignored directories excluded.

### VER-003 — Unsafe or missing paths

The checker MUST reject missing required files, unsafe symlinks or ancestors and unsupported tracked files.

### VER-004 — Static audit behavior

Run uv run --locked python tools/check_repo.py at root (or --root PATH). It MUST read metadata with safe YAML and reject duplicate keys; validate asset shapes, Python syntax, links, local references, pinned historical references and recognized dependencies; return nonzero with path-qualified errors on violations.

### VER-005 — Change Audit base

For history-sensitive changes MUST supply --base <exact-base-commit> with complete Git history. Missing, zero or unavailable bases fail closed; without --base the checker explicitly reports Change Audit NOT RUN.

### VER-006 — CI candidate comparison

CI MUST check actual PR merge checkout against the PR event base SHA, and main push against the event before SHA; fetch full history.

### VER-007 — Locked verification commands

Status: RETIRED

Reason: Split independently verifiable obligations under the approved SEM-04 migration; original obligations preserved in the replacements.

Replaced-by: VER-018, VER-019

### VER-008 — Scope of static evidence

Static and Change Audit MUST NOT be treated as proof of actual execution, URL privacy, licensing, source acquisition time, remote file/member bytes, installed Framework dependencies, dynamic imports or absence of research bias; review actual evidence separately.

### VER-009 — Read-only audit

audit-repo MUST perform read-only compliance review, inspect Git diff and actual results, report blocking errors and REVIEW/failed/unverified checks separately, and not modify, delete or publish assets without separate authorization. Requested fixes use the matching skill and rerun the audit.

### VER-010 — Regression and focused tests

Formal changes MUST preserve existing correct behavior and include focused tests where applicable; retain regression verification. Avoid unnecessary abstraction or empty modules.

### VER-011 — Actual TDD evidence

New or corrected testable behavior MUST have genuine Red evidence: an actual identified test failing for the expected missing or incorrect behavior, not an environment, syntax or collection failure, followed by the same test passing after implementation. MUST NOT weaken the test to obtain Green. If refactored, rerun applicable checks. MUST NOT fabricate Red for characterization of existing behavior; a passing initial characterization test is legitimate.

For development subject to VER-020, MUST record Red and Green at their corresponding exact commit states, with no uncommitted changes affecting execution, before proceeding to the next formal stage. Preserve test identifiers, commands, actual execution times, expected and observed Red failure, Green result, commit SHAs, environment/dependency versions and necessary original execution evidence. Conditions MUST be compatible; explain relevant differences and establish that they do not account for Green. Reuse existing local or remote environments and focused tests; final applicable locked verification remains governed by VER-018/019. Shared evidence may be referenced. Record evidence in the existing PR under VER-012/015 and preserve necessary evidence durably under GOV-011/012, including before temporary artifacts expire.

### VER-012 — PR verification record

Formal PRs MUST identify objective, scope, applicable requirements, changes, actual verification, evidence and limitations; distinguish implementation complete, verification complete and accepted.

### VER-013 — Required test failure

Required failures, undefined steps, missing Scenario collection or unexecuted applicable verification MUST NOT be reported as accepted. Reviewed inapplicability requires reason; do not use skip, xfail, removal or weaker assertions to hide defects.

### VER-014 — CI separation

Repository CI, affected asset CI and formal Experiment Execution MUST be distinguished. Use impact-based verification conservatively when scope is unknown; root CI need not rerun all historical experiments. Logical engineering gates are Repository Integrity, Specification Integrity, Automated Verification and Code Quality, not mandatory separate jobs.

### VER-015 — Evidence integrity

Never invent reference/data/result or test outcome evidence. A failed or unexecuted test MUST NOT be labeled PASS; preserve applicable failed-run evidence.

### VER-016 — Secret pattern scan

The security scan MUST reject prohibited sensitive filenames and recognizable credential patterns; .env.example is allowed only without secrets. No credential value is printed in errors or reports.

### VER-017 — Private-link review

Possible private cloud/note links MUST be separate REVIEW findings and inspected manually; pattern detection is incomplete and CI cannot prevent already-pushed exposure. Review intended additions before staging/pushing, revoke or rotate exposed credentials and do not publish secret values.

### VER-018 — Applicable locked verification

For formal changes MUST run applicable locked checker, pytest, Ruff lint and formatting checks and report actual results. CI runs root checks; affected independent Framework verification is covered by DEP-004.

### VER-019 — Pre-PR checker verification

MUST run the locked repository checker before submitting the formal PR. Applicable exact-base verification is governed by VER-005 and PR/main CI by VER-006.

### VER-020 — Preserved commit-based development history

For formal development of new or corrected testable program behavior, MUST preserve the genuine development sequence in Git by cohesive, independently verifiable capability, not by individual Requirement, Scenario or test. Multiple capabilities and complete cycles may share a PR; a stage may have multiple commits.

- MUST establish applicable specifications and acceptance conditions before implementing the target behavior (`spec:`), then applicable Gherkin behavior (`feature:`), executable tests with genuine Red (`test:`), and target implementation with Green (`feat:` or `fix:`). Optional behavior-preserving refactoring (`refactor:`) follows verified implementation. VER-011 governs actual Red/Green. Commit each formal stage when it occurs; do not retroactively construct a sequence.
- MUST reuse sufficient existing Spec/Feature/test versions where applicable and identify their exact references or justified inapplicability in the PR; no empty or duplicate stage commits. Existing regression tests may establish Red at an identified existing commit. Public contract changes require human approval. If a contract is found insufficient, resolve it before further affected implementation and preserve the actual correction cycle.
- MUST determine applicability from actual changed behavior: defect corrections include regression evidence; pure refactoring may retain existing contracts and tests; characterization tests may initially pass; imported existing behavior is distinct from new integration behavior. Pure specification/documentation, data registration, dependency maintenance or experiment execution without new or corrected testable program behavior does not require a synthetic Red/Green cycle. Exceptions outside these rules require recorded human approval; evidence fabrication is never permitted.
- MUST use a truthful conventional-style commit message with type and nonempty description; scope SHOULD be included (`type(scope): description`, or `type: description`). Types include `spec`, `feature` (behavior specification, distinct from implementation `feat`), `test`, `feat`, `fix`, `refactor`, `docs`, `data`, `chore`, `ci` and `build`. Requirement traceability is required where applicable, not necessarily in the message. Plan ID and body are optional. The actual diff MUST reflect the stage: no target implementation in its preceding specification, feature or Red test commit; necessary fixtures or nonfunctional scaffolding are allowed.
- MUST preserve original formal stage commit SHAs and ancestry; MUST NOT amend, rebase, reset, force-push or otherwise rewrite established formal development history. Draft exploration may be organized before formal stages without misrepresenting actual work; imported behavior MUST NOT be represented as a newly performed TDD cycle. History-preserving merges and reverts are allowed. Use new corrective commits for discovered errors.
- Formal PRs MUST use Merge Commit; repository merge settings MUST allow merge commits and disable squash and rebase merging, keep auto-merge disabled, and remain compatible with non-linear history. Preserve necessary evidence before deleting merged branches. Review the actual history, diff and execution evidence; message order alone MUST NOT be treated as proof of the real development process.

Activation: The new commit-based obligations in ARCH-020, VER-011 and this requirement take effect for formal development cycles started after the coordinated contract and operating-guidance PR is merged, main CI passes, and the required merge settings are verified. MUST record the effective baseline and evidence in the authorized plan/PR. Until then the existing SDD/BDD/TDD and actual evidence obligations remain mandatory; do not retrospectively apply the new commit requirements to previous work. Do not claim activation while a prerequisite remains unverified.

## Acceptance Criteria

- VER-001: Method: pytest — Verify legal roots, mandatory paths and rejection of unapproved entries; specs/features remain optional directories.
- VER-002: Method: pytest — Exercise tracked/untracked, staged and standalone paths and ignored output/cache paths.
- VER-003: Method: pytest — Verify missing-path and symlink rejection.
- VER-004: Method: pytest — Exercise invalid metadata, syntax, references and permitted cases; review actual checker exit result.
- VER-005: Method: pytest — Reject invalid/unavailable bases; review actual no-base status and exact-base command.
- VER-006: Method: manual-review — Inspect actual CI checkout, event base and logs; no branch-tip substitution.
- VER-018: Method: manual-review — Inspect applicable actual locked commands, status, environment, logs, root CI and affected independent Framework verification evidence.
- VER-019: Method: manual-review — Verify the actual locked checker ran on the exact candidate and applicable base before PR creation using recorded SHA, command, time and output; retain missing historical timing evidence as unverified.
- VER-008: Method: manual-review — Inspect report limitations, distinct manual findings and underlying evidence.
- VER-009: Method: manual-review — Review audit task scope, outputs and unchanged assets; verify a requested repair was independently authorized.
- VER-010: Method: manual-review — Review changed behavior, focused coverage and baseline regression evidence.
- VER-011: Method: manual-review — Inspect actual Red/Green and any refactor evidence, equivalent test conditions and retained assertions; for applicable post-activation changes confirm exact commit states, actual execution records and durable necessary evidence. Confirm no misleading failure reason.
- VER-020: Method: manual-review — Inspect actual capability-level development history, applicability, Spec/Feature references, stage diffs, test evidence and authorized exceptions; confirm original stage SHAs are retained after Merge Commit, settings and activation conditions are verified, and historical work is not retroactively represented as compliant. Use a real post-activation change to establish operational conformance.
- VER-012: Method: manual-review — Review actual PR and acceptance status against underlying evidence.
- VER-013: Method: manual-review — Check actual collection and results; inspect skipped or blocked checks and approved reasons.
- VER-014: Method: manual-review — Review applicable CI gates, impact decisions and separately triggered formal runs.
- VER-015: Method: manual-review — Compare claims with actual logs, records and evidence availability.
- VER-016: Method: pytest — Exercise sensitive-file and credential redaction cases without real credentials.
- VER-017: Method: manual-review — Review link findings and pre-push checks without disclosing secrets.

Criteria are acceptance obligations, not claims of execution. Historical migration checks and gaps are retained in the [contract index](../../docs/asset-contract.md#historical-provenance). A mapped criterion does not itself establish PASS.

## Dependencies

- [Architecture](../architecture.md) and [Specification Standard](../specification-standard.md) define the shared architecture and syntax.
- [AGENTS.md](../../AGENTS.md) provides operating guidance. The [contract index](../../docs/asset-contract.md) links the authoritative domain Specs; source mappings are historical evidence, not a second authority or registry.

## Non-goals

No new research strategy, engine, tool selection or changes to protected historical records.
