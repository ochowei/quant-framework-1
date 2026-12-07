# IP-07A baseline inventory (non-normative)

Date: 2026-12-07 UTC. This document records the pre-migration audit, not a new contract. The current AGENTS.md and asset-contract.md remain effective. No implementation or historical record changes are authorized by this inventory.

## Pinned baseline

- Main at inspection: `84e2c2f84a1a8e6fdce5bc0a28b9b643cbcdaf43`, identical to IP-06 closure (PR #10).
- Tree: `e7454b380f6c7a4b591d8dcefbaa3b095c387f50`. GitHub's recursive tree response was not truncated. Inspection was remote; no local checkout or user's working tree was inspected.
- Fresh rerun: [CI 47752501364, job 146493017990](https://github.com/ochowei/quant-framework-1/actions/runs/47752501364/job/146493017990). Exact baseline checkout; CPython 3.12.16 on Linux; uv sync --locked; Change Audit base `7eb14158edbd2ab3e58c60b6eb5036271f6584b0`.
- Actual logs: Static Audit PASS, Change Audit PASS, pytest 75 passed (2.56 s), Ruff lint PASS, Ruff format 24 files already formatted. REVIEW at tools/check_repo.py line 73 (private-link regex definition itself); not proof that all public links or licenses are valid.
- The branch API reported main unprotected. PR authorization remains a mandatory human process; technical branch protection is not established. Do not change protection in A.

## Asset inventory

| Type | Observed at pinned tree |
| --- | --- |
| Framework | No registered Framework; frameworks/README.md only. No actual Framework environment to execute. |
| Dataset | treasury-debt-to-penny, version 1.0; one registered Snapshot 2024-01-acquired-20261207; one 3938-byte JSON input; 21 observations, 2024-01-02 through 2024-01-31 per manifest/acquisition evidence. |
| Lib | libs/__init__.py and references.yaml only; no standalone reusable research module. |
| Script | scripts/treasury_debt_study.py; scripts/references.yaml. |
| Result | outputs/index/push-47749231783-1.yaml, the one formal index; pinned research commit 61a2b8803c1b574c7dec925b575aef751dbfb76e. |
| Skills | manage-framework, manage-dataset, manage-lib, manage-script, audit-repo, manage-implementation-plan (V1.3). |
| Tests | tests/test_asset_audit.py, tests/test_repository_layout.py, tests/test_treasury_debt_study.py (75 collected and passed); tests/ip06a_lifecycle.sh (historical separate lifecycle exercise; not rerun by this CI). |
| Checks | tools/check_repo.py, tools/repo_audit/integrity.py, tools/repo_audit/dependencies.py. |
| Workflows | ci.yml, ip06-gate0.yml, ip06b-acquire.yml, ip06c-reproduce.yml. |
| Environment | .python-version, pyproject.toml, uv.lock; no current Framework-specific locks. |

## Historical evidence

| Record | SHA-256 | Current inspection |
| --- | --- | --- |
| Snapshot input | e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3 | Manifest and tracked bytes present; original acquisition and locked execution evidence recorded; no fresh raw-byte digest in A. |
| Formal result JSON | 5777e3cc52297d4062c7bc01a4787a230cba818b3f8807edd1105345a691e0a5 | Pinned index and original formal evidence present. |
| IP-06A retained ZIP | 00432a9e021f2fab2fa99c54e66b37de91ec443f35d7fb5b6c50fd7e28cfb922 | Owner-controlled Drive metadata readable; SHA-256 matches; 25439 bytes. |
| IP-06B retained ZIP | 364b02965bb8284509104c41e6b1a40b71cc541cc68044449e3270e8992e6bf9 | Owner-controlled Drive metadata readable; SHA-256 matches; 2623 bytes. |
| IP-06C retained ZIP | 2ec807b28e661e6342956ff903d517e9c83c9fc3a55c5f9497eed135d7d05b91 | Owner-controlled Drive metadata readable; SHA-256 matches; 2685 bytes. |

All three archives were reported not shared. Metadata access and provider-reported hashes are not a new download, byte-level ZIP verification, or member extraction; those remain to be verified for F/G as applicable. No private locator is published. Original study and evidence remain in docs/ip06b-study.md, docs/ip06b-formal-execution.md and docs/ip06c-reproduction.md. Point-in-time availability remains unverified; the study is descriptive, not a trading strategy. Do not rewrite the original result index.

## Contract migration inventory

See [ip07a-contract-inventory.md](ip07a-contract-inventory.md). All migration entries remain PENDING unless explicitly marked as proposed retention; no new normative IDs assigned in A.

## Pilot B candidate (OPEN — approval required)

Implement a real planned Specification Audit behavior: reject duplicate active Requirement IDs across registered Markdown Spec files. This is a small first slice of G03/Specification Audit, not a fabricated defect or new research strategy. Proposed acceptance: two legal distinct IDs pass; two active definitions of the same ID in separate files fail with both source locations; repeated references, fenced examples and inactive historical references do not count as definitions under the approved B-stage syntax. Invalid syntax remains separate. Scope: only the minimal checker behavior and targeted tests; E builds the full audit. At D, after B defines the exact grammar and after explicit approval, capture a failure caused by the missing behavior, then the same tests passing; preserve baseline regression and audit. No Pilot B implementation in A. If B reveals a conflict, seek approval before proceeding.

## Status

Baseline CI and source inventory inspected. A is not complete until inventory review and formal PR acceptance (including main CI), and any applicable unresolved requirement is addressed or explicitly tracked. No baseline code, tests, contracts, snapshots or historical results changed.
