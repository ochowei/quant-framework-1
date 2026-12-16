# Treasury Debt to Penny reproduction experiment

Spec category: Experiment

Authority status: EFFECTIVE on main.

## Objective

Reproduce the original January 2024 descriptive study under its unchanged fixed method and acceptance conditions; exercise run-experiment and preservation with new run identities, not a trading strategy.

## Scope

The [original authoritative study definition](https://github.com/ochowei/quant-framework-1/blob/61a2b8803c1b574c7dec925b575aef751dbfb76e/docs/ip06b-study.md) is pinned at commit 61a2b8803c1b574c7dec925b575aef751dbfb76e, with original run push-47749231783-1. This experiment specializes EXP-011, EXP-012, EXP-013, EXP-009, SNAP-007, RESULT-002 and ARCH-015/022. It does not redefine the original research question or shared requirements.

## Requirements

### TREASURY-001 — Fixed original conditions

The new execution and independent reproduction MUST use the original research commit, exact acquired input bytes, original lockfile, command and deterministic calculation. No API refresh, method or parameter search is permitted.

### TREASURY-002 — Exact result

Both executions MUST satisfy the original accounting and independent Decimal calculation acceptance conditions and produce exactly the original result JSON bytes, including all 21 observations and zero accounting identity violations.

### TREASURY-003 — Independent runs

Two fresh hosted jobs MUST execute the pinned method separately, with unique execution IDs, independent environments, original input and lock hashes verified and actual comparison against the retrieved original result. No shared execution outputs are used as inputs to either calculation.

### TREASURY-004 — Evidence and preservation

Each run MUST record the readiness, pre-execution, post-execution and preservation evidence, original and new identities, actual commands, code, environment and member hashes. Preserve the complete archives and safe immutable indexes without modifying original evidence. Verify archived bytes and access; a CI upload alone is not final preservation.

### Experiment Definition (informative)

| Field | Fixed value |
| --- | --- |
| Research commit | 61a2b8803c1b574c7dec925b575aef751dbfb76e |
| Original execution | push-47749231783-1 |
| Original reproduction | reproduction-47750395386-1 |
| Dataset | treasury-debt-to-penny |
| Snapshot | 2024-01-acquired-20261207 |
| Input | datasets/treasury-debt-to-penny/data/2024-01.json |
| Input SHA-256 | e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3 |
| Lock SHA-256 | 3f604b510f56faa1ae091bc86fb3fdc69437c3c3dd167e051a660537b216cd5e |
| Expected result SHA-256 | 5777e3cc52297d4062c7bc01a4787a230cba818b3f8807edd1105345a691e0a5 |
| Original ZIP SHA-256 | 364b02965bb8284509104c41e6b1a40b71cc541cc68044449e3270e8992e6bf9 |
| Original independent ZIP SHA-256 | 2ec807b28e661e6342956ff903d517e9c83c9fc3a55c5f9497eed135d7d05b91 |
| Environment | Ubuntu hosted runner, CPython 3.12.16, uv 0.13.13, clean locked install |
| Command | uv run --locked python -m scripts.treasury_debt_study --input datasets/treasury-debt-to-penny/data/2024-01.json --sha256 e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3 --output outputs/local/treasury_debt_study/<execution-id>/result.json |
| Comparison | byte-for-byte equality of source and result JSON; execution log metadata may differ |
| Random seeds | Not applicable: deterministic integer/Decimal method |
| Research controls | Descriptive accounting of acquired records only. No time-sensitive forecast, universe selection, model fitting, portfolio, costs, benchmark or trading. PIT remains unverified. No search or retuning. |

## Acceptance Criteria

- TREASURY-001: Method: reproduction — Check out original full commit, verify input and lock SHA-256 and run original command in exact locked environment.
- TREASURY-002: Method: reproduction — Original script accepts exact arithmetic and 21 observations; compare result bytes and hash to original.
- TREASURY-003: Method: reproduction — Execute two independent hosted jobs and record distinct run IDs and separate evidence.
- TREASURY-004: Method: manual-review — Verify retrieved original and new evidence, archive member hashes, accessible preservation and safe new indexes; inspect actual history and recorded gate statuses.

## Dependencies

- Original [study](https://github.com/ochowei/quant-framework-1/blob/61a2b8803c1b574c7dec925b575aef751dbfb76e/docs/ip06b-study.md), [formal execution](https://github.com/ochowei/quant-framework-1/blob/3e5464c367fe27d8c33aecd580fec3cffba51473/docs/ip06b-formal-execution.md) and [independent reproduction](https://github.com/ochowei/quant-framework-1/blob/3e5464c367fe27d8c33aecd580fec3cffba51473/docs/ip06c-reproduction.md).
- [Formal and independent execution evidence](https://github.com/ochowei/quant-framework-1/blob/3e5464c367fe27d8c33aecd580fec3cffba51473/docs/ip07f-experiment-evidence.md); [historical reproduction workflow (pinned)](https://github.com/ochowei/quant-framework-1/blob/0b10c948ff4ca5c2250f5493a08a572802cb0746/.github/workflows/treasury-reproduction.yml). The dedicated current workflow has been retired; its pinned definition and the fixed execution requirements above remain available for independent reproduction.
- Repository experiment, dataset, Snapshot, result and verification contracts; run-experiment Skill.

## Non-goals

No changes to source data, original implementation or acceptance, no trading, no statistical predictive claim, no PIT proof, no cross-platform proof or new research engine.
