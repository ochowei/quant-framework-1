---
name: run-experiment
description: Resolve, execute, validate, preserve and independently reproduce quantitative research experiments within authorized scope; distinguish exploration from formal runs and evidence from hypothesis outcomes.
---

# run-experiment

## Purpose and trigger

Use to execute an exploration, formal experiment or reproduction. Not an asset-development skill or research-report authoring service.

## Required reading

Read AGENTS.md, docs/asset-contract.md, specs/architecture.md, specs/specification-standard.md and specs/repository/{dataset,snapshot,experiment,result,dependency,verification,governance}.md. Read the applicable Experiment Spec/Definition and actual asset contracts. The Specs govern formal execution after the authorized cutover; the contract index preserves historical provenance.

## Inputs

Authorized execution mode and scope, intended method and acceptance conditions, exact asset/code versions, inputs and Snapshot identity, parameters, environment, command, expected evidence and permitted storage/access.

## Workflow

1. Resolve the definition and applicable assets; distinguish exploration from a formal run or reproduction. If an asset or contract is missing, report the gap and route to the relevant management skill only within authorized scope.
2. Readiness: inspect actual source availability, rights, Snapshot identity and byte integrity, dependencies, locked environment and execution interface. Do not silently substitute data or code.
3. Pre-execution: for formal runs fix actual code, data, parameters/search space, command, environment, applicable seeds and acceptance criteria. Apply EXP requirements for information timing, historical universe, splits, leakage, costs, baseline and evaluation only as applicable; document any reviewed inapplicability. A fixed Snapshot is not evidence of point-in-time availability.
4. Execute the authorized method. Assign an independent execution ID; preserve actual commands, outputs, errors and candidate search evidence. Exploration may be lighter, but promotion to formal research requires a separately fixed run and appropriate independent validation.
5. Post-execution: validate data, method, execution and reproduction separately from hypothesis performance. Compare only under the predefined criteria; do not retune or relax criteria after seeing results. A negative hypothesis outcome can be a valid experiment.
6. Preservation: keep complete original outputs available through required integrity checks, research analysis, and independent reproduction. Then retain a minimally sufficient, hash-verifiable formal Result under `specs/repository/result.md`; record every original output hash and whether it was retained or discarded. Retained outputs must be retrieval-verified, discarded outputs must be marked unavailable, and external storage is optional. Do not overwrite prior indexes or expose private storage locators. Formal repository changes use a branch and human-reviewed PR.
7. Deliver execution ID, result, applicable verification status, evidence, limitations and unresolved blockers. For reproduction, use pinned original conditions in an independent environment and compare the agreed outputs/tolerance; keep the new record separate.

## Outputs and verification

Record the four logical gates (Readiness, Pre-execution, Post-execution, Preservation), the actual run and result, exact provenance and independent reproduction evidence where applicable. Gate success requires evidence, not a file's existence or root CI success. Preserve failures and distinguish PASS, FAIL, BLOCKED, NOT_RUN, UNVERIFIED and reviewed NOT_APPLICABLE.

## Stop conditions

Block formal execution on missing necessary source bytes, integrity mismatch, unavailable environment, unapproved method/scope or unresolved information timing needed by the study. Never fabricate evidence, claim unexecuted checks passed, perform live trading as verification, or change external data/notes without authorization. Report any partial execution accurately.

## Manual GitHub Actions research workflows

For manual runs, use `dry_run` to validate without research outputs and `exploration` for an authorized exploratory execution. A `formal_research` request MUST fail closed unless the Study is explicitly registered with a frozen formal contract. Both data-use and any applicable publication-rights attestations remain required. Onboard a future research Script through allowlisted inputs, command mapping, output verification, summary rendering, and a thin `workflow_dispatch` caller for the shared reusable workflow. Actions Artifacts are temporary transfer evidence; successful formal execution stays pending until the distinct Result acceptance gates pass. Follow `REW-001`–`REW-007`, `EXP-011`–`EXP-013`, and `RESULT-001`–`RESULT-010`.
