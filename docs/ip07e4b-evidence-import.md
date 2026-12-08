# IP-07E4b — Reviewed non-test evidence import (operational guidance)

## Purpose and trust boundary

The generated traceability report supports non-test methods declared in SPEC-021/023/024. An external reviewed evidence bundle is supplied explicitly to the existing pytest verification plugin. No central Requirement registry, automatic acceptance, new mandatory service or authority cutover. Normal migration CI does not import unreviewed evidence.

The bundle's subject is the exact clean candidate commit. Historical execution evidence can refer to a reachable ancestor, but only after an authorized independent reviewer actually determines that its evidence establishes the exact current criterion. A matching hash establishes bytes, not truth, identity, semantic adequacy or human authorization. The authorized reviewer/operator supplies the reviewed manifest SHA-256 independently; the implementing agent MUST NOT calculate and supply that pin as a substitute for human review. Reviewer/verifier name separation is a basic consistency check, not identity authentication. Record authorization outside the tool. This mechanism is not a cryptographic signature or tamper-resistant execution environment. Use a trusted clean checkout and protected evidence storage. Do not publish private paths, identifying reviewer details or sensitive artifacts in public CI.

## External bundle format (schema version 1)

A JSON manifest outside the repository contains exactly schema_version (integer 1), subject_commit (full exact Git SHA) and records (nonempty list). Each record has the following fields, all nonempty strings except files:

- requirement, spec_path, method, criterion: exact current ID, repository-relative specification path, declared non-test method and full criterion description.
- status: PASS, FAIL, BLOCKED, NOT_RUN or UNVERIFIED. NOT_APPLICABLE is accepted only with the additional reviewed applicability fields described below.
- executed_commit: actual full Git commit, reachable from the subject; historical executions require explicit review basis.
- verification_id, procedure, environment, observed_result, limitations: actual verification identity, command or review procedure, conditions, findings and limitations.
- verifier, reviewer, review_basis: actual independent roles and the review justification; never a fabricated identity or placeholder.
- files: nonempty array of objects with path and sha256 only. Paths are canonical bundle-relative regular files, not absolute paths, traversal or symlinks. The file contents must match the exact lowercase SHA-256 and must not be empty.

A NOT_APPLICABLE record alone adds exactly two nonempty fields: applicability_scope (literal repository-candidate) and applicability_reason (specific reviewed reason covering the complete exact candidate scope). Its executed_commit must equal the subject commit. A pilot-specific limitation, an absent production example or an unavailable prerequisite is not by itself a repository-level exclusion. The external authorized reviewer must determine applicability and independently supply the manifest digest. Do not change a previously failed, blocked or unverified check to NOT_APPLICABLE merely to meet coverage. All existing artifact, review, exact criterion and clean-tree checks remain required. Test criteria cannot be excluded by this non-test importer.

Criterion identity is the tuple of ID, path, method and full description, not a generated line number or an assumed one-record-per-requirement mapping. Duplicate or ambiguous criteria and records fail closed. The importer checks the exact manifest digest, all declared references and all actual evidence members before applying any record. A changed candidate, wrong digest, unknown criterion, duplicate record, invalid status or missing/mismatched member rejects the entire bundle.

## Usage after actual human review

```bash
uv run --locked pytest --strict-markers --verify-scenarios \
  --non-test-evidence=/absolute/private/bundle/evidence.json \
  --reviewed-evidence-sha256="$HUMAN_APPROVED_MANIFEST_SHA256" \
  --traceability-report=/absolute/private/reports/traceability.json
```

The environment variable is an input from the authorized reviewer, not a command to self-approve a new bundle. Execute in the trusted clean repository root; use an output outside the repository. Retain the manifest, referenced artifacts and report securely. The report includes imported records and pin; it may contain private review information. Do not automatically upload it to public CI.

Missing evidence remains NOT_RUN. Determinate FAIL contributes to execution but not verified coverage and fails the verification command. BLOCKED, NOT_RUN and UNVERIFIED never contribute to verified coverage. An optional `--require-complete-verification` rejects V != A; it does not authenticate human approval or establish semantic equivalence. Existing root/Framework separation remains; this import is root-only and does not aggregate independent Framework reports. A reviewed NOT_APPLICABLE criterion is retained in the report with its reason and omitted only from applicable criterion evaluation; a mandatory Requirement is excluded from A only if every criterion has reviewed repository-candidate NOT_APPLICABLE status. Mixed requirements retain their remaining obligations, missing or failed tests cannot be hidden, and excluded_not_applicable lists the excluded mandatory IDs. A zero denominator remains N/A, and --require-complete-verification rejects a zero applicable denominator rather than declaring completeness. No automatic rebase of old evidence or inferred N/A exclusion. Re-review any new subject commit. This mechanism is not enabled as a final mandatory gate.

## Actual development evidence

- Baseline main 72a90364e0f589f7d4cc2e9812665c5b130dd168: 282 tests; A=T=167, E=V=51.
- Test-first c10febba3dd7d2e8d97c40d1b20874866f306c72, [CI 47805442873](https://github.com/ochowei/quant-framework-1/actions/runs/47805442873), job 146582070663: 22 new cases failed because the evidence options/report interface did not exist; 282 previous tests passed. This is public-interface Red, not 22 independently isolated internal behavior failures.
- Implementation 586c5885efe75ac81981e1025adc610b96c76c02, [CI 47805746006](https://github.com/ochowei/quant-framework-1/actions/runs/47805746006), job 146583118168: 304 tests, 3/3 BDD; audit/lint passed; Ruff formatting flagged three files. Operational CI 47805745999 reached 305 tests and root checks but failed formatting before independent operations. Apply the observed formatter diff and rerun both workflows.
- The 22 synthetic test cases demonstrate four methods, rejected invalid inputs, explicit nonpassing statuses and incomplete verification. They are not evidence of the actual 116 pending requirements. Do not count a synthetic reviewer as an actual human or automatically transfer old F evidence to the current candidate.

## Next

Review actual F archives and other non-test evidence against exact criteria, record genuine reviewer decisions and pin only reviewed records. Complete semantic and applicability review in E4c before G; no early full acceptance. Independent reviewer identity and actual source accessibility remain manual controls.
