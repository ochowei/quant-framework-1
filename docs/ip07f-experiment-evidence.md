# IP-07F formal experiment and independent reproduction evidence

This is a non-normative evidence record for the [fixed experiment specification](../specs/experiments/treasury-debt-reproduction.md), committed before execution at `fefc47f0418298dcf9e31bd431d2646f8b461b0d`. Actual research code remains the original commit `61a2b8803c1b574c7dec925b575aef751dbfb76e`. No change to the original data, method, acceptance, result index or historical archives.

## Actual four-gate execution

The run-experiment Skill was followed for the descriptive Treasury study. [Workflow 47795773985](https://github.com/ochowei/quant-framework-1/actions/runs/47795773985) ran two separate GitHub-hosted Ubuntu jobs without dependency caching, each with Python 3.12.16, uv 0.13.13 and the original lock hash. Both jobs retrieved the two historical GitHub ZIP archives, checked the original recorded ZIP digests, extracted their members, compared source bytes with the pinned input, and compared result bytes with one another. The retained historical private copies were also confirmed accessible by Drive metadata with unchanged original ZIP hashes; their bytes were not independently downloaded from Drive in this session.

| Gate | Actual outcome |
| --- | --- |
| Readiness | PASS: exact Git commit, clean checkout, input and lock digest, original archive retrieval and member checks, original locked install; licensing and provider documented by original study |
| Pre-execution | PASS: fixed original method and expected exact result before run; no data refresh, candidate search, retuning or timing-dependent prediction |
| Post-execution | PASS: both jobs ran the original command, exact integer/Decimal cross-check, 21 observations, zero identity violations, result SHA-256 and byte comparison with both original results, 75 original tests, original audit and Ruff |
| Preservation | PASS: both new complete ZIPs downloaded, actual ZIP SHA-256 and every listed member SHA-256 verified locally, copied into the existing private owner-controlled folder, verified stored checksum and unshared state; new immutable index candidates submitted for human review |

## New executions

| Execution | Job | Artifact | ZIP SHA-256 | ZIP bytes | execution.txt SHA-256 |
| --- | --- | --- | --- | --- | --- |
| ip07f-formal-47795773985-1 | 146549017872 | [16047643292](https://github.com/ochowei/quant-framework-1/actions/runs/47795773985/artifacts/16047643292) | b79dfea2ee39d82c7a723d004bfcb38393a889620cf54c1bf0f7930a2e54d38d | 5150 | 94c4cb2923d80d7046f0138cb3fa2b9efc65a4e62605b4c3f4b99869e2f2bb7d |
| ip07f-independent-47795773985-1 | 146549018624 | [16048567158](https://github.com/ochowei/quant-framework-1/actions/runs/47795773985/artifacts/16048567158) | aead31ea8df9b294cc8efe7e38fec8d531e32d7d20263006c7105cea47f6aa24 | 5153 | adccca793adec86c6db702bbdbba33cd19dabd22b3ea02b51fa3972a2cce4083 |

Both archives contain source.json, result.json, execution.txt, readiness.log, execution.log and SHA256SUMS. Their member checks were performed on the downloaded ZIP bytes, not inferred from provider metadata alone. The owner-controlled copies were verified by Drive metadata after upload; no private locator is stored in Git. The GitHub artifacts are time-limited, so the retained owner-controlled copies are required evidence. The execution records differ by identity and environment-specific logs; source and deterministic result bytes match exactly.

Input SHA-256: `e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3`.

Result SHA-256: `5777e3cc52297d4062c7bc01a4787a230cba818b3f8807edd1105345a691e0a5`.

Original lock SHA-256: `3f604b510f56faa1ae091bc86fb3fdc69437c3c3dd167e051a660537b216cd5e`.

Commands: the exact original invocation, changing only the output directory to the new execution ID; see the two new indexes. The original result and Snapshot remain unchanged.

## Actual result

| Field | Value |
| --- | --- |
| First observation | 2024-01-02 |
| Last observation | 2024-01-31 |
| Observation count | 21 |
| First total (USD cents) | 3399012752206683 |
| Last total (USD cents) | 3419115040239364 |
| Net change (USD cents) | 20102288032681 |
| Identity violations | 0 |
| Missing weekdays | 2024-01-01, 2024-01-15 |

## Acceptance and limits

TREASURY-001–003 verified by actual pinned execution and independent comparison. TREASURY-004 archive preservation and index candidate evidence verified; formal index registration and final acceptance remain pending human PR merge and post-merge CI. The result is descriptive accounting of acquired historical records. PIT remains unverified; no trading decisions, forecasting, historical universe, portfolio benchmark, costs, parameter selection, model splits or stochastic seed apply to this fixed study. This does not prove strategy performance, absence of research bias, or cross-OS portability. The new execution workflow does not replace the original program or use the new root dependencies to rerun old research. The candidate traceability report has four new requirements; non-test evidence integration and full acceptance coverage remain open. No fabricated Red is claimed for executing unchanged existing behavior.
