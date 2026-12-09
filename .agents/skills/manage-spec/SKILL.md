---
name: manage-spec
description: Create, update, retire or review repository, asset and experiment specifications; maintain stable Requirement IDs, acceptance criteria and verification references without self-approving contracts.
---

# manage-spec

## Purpose and trigger

Use for new or changed public contracts, requirement lifecycle changes, acceptance design and specification reviews. It does not authorize implementation or final acceptance.

## Required reading

Read root AGENTS.md, docs/asset-contract.md, specs/architecture.md, specs/specification-standard.md and the relevant domain or asset Specs. Treat the Specs as normative after the authorized cutover; report conflicts rather than weakening requirements.

## Inputs

Requested outcome, affected authority and existing IDs, approved scope, existing behavior, applicable verification evidence and dependencies.

## Workflow

1. Locate applicable Specs and equivalent requirements. Identify affected assets, tests, callers and existing formal results; classify the Spec and choose the permitted location.
2. Propose the smallest sufficient, atomic normative requirement and explicit acceptance criteria. Use the established identifier grammar; preserve stable identities and retirement/replacement history. Do not invent a second authority or maintain a manual ID registry.
3. Define applicable Gherkin, direct pytest or non-test verification. Reference stable IDs and identify the evidence needed. Do not equate test counts or a declaration with actual verification.
4. Record impact, conflicts, authority and proposed changes. Seek human approval for public contract, architecture or scope changes before effective change. Do not relax acceptance merely to pass implementation or improve an experiment result.
5. Within approved scope, edit Spec and applicable verification definitions. For work subject to VER-020, commit new or revised Spec as `spec:` before its applicable Gherkin `feature:` stage; reference sufficient existing versions instead of duplicating them. Use the Specification Standard for tags and acceptance references. Coordinate with the asset skill for executable tests and implementation; never include the target implementation in preceding Spec or Feature stages. If a later contract correction is needed, obtain the required approval and preserve the actual corrective sequence.
6. Run relevant audit and tests and submit a branch PR with the requirement, verification and evidence record under AGENTS.md. The appropriate asset skill handles implementation; the experiment skill handles execution.

## Outputs and verification

Produce the candidate Spec/diff, IDs, acceptance conditions, traceability references, impact analysis and approval or pending decision record. Review semantic sufficiency and authority manually in addition to static checks; report actual execution status separately.

## Stop conditions

Stop on conflicting authority, unknown dependencies, missing necessary evidence, unapproved public-contract changes or attempts to recycle a retired ID. Report the blocker and bounded alternatives. Never approve or merge your own changes automatically.
