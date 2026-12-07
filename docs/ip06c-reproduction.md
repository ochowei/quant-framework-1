# IP-06C independent reproduction

The original formal run is `push-47749231783-1`, recorded in `outputs/index/push-47749231783-1.yaml` (merged in PR #9). Do not modify that immutable index or its result.

The independent runner checks out the exact research commit `61a2b8803c1b574c7dec925b575aef751dbfb76e` in a fresh GitHub-hosted job, starts without a virtual environment, disables dependency caching, uses Python 3.12.16 and uv 0.13.13, and verifies both the original Snapshot bytes and locked dependencies. Only the output directory/execution ID changes. The primary result is deterministic; require the full result JSON SHA-256 to match the formal execution exactly. All original known-answer tests and audits are rerun. The regular PR CI checks the candidate against its actual base, including preservation of historical evidence.

Original evidence was retrieved from the retained owner-controlled archive before this run. The ZIP SHA-256 `364b02965bb8284509104c41e6b1a40b71cc541cc68044449e3270e8992e6bf9`, input SHA-256 `e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3`, result SHA-256 `5777e3cc52297d4062c7bc01a4787a230cba818b3f8807edd1105345a691e0a5`, and execution record were read from the retrieved archive and matched against the formal record. The private locator remains outside Git.

The second execution must have its own retained evidence. Record the CI run, result comparison, archive verification and final acceptance after actual execution. No change to the research question, data, calculation or acceptance standard. This checks reproducibility of the descriptive study, not predictive performance or point-in-time availability.

## Actual acceptance evidence (2026-12-07)

- Original execution: `push-47749231783-1`; independent execution: `reproduction-47750395386-1`.
- [Independent CI 47750395386](https://github.com/ochowei/quant-framework-1/actions/runs/47750395386), job 146401650583: PASS. Exact commit, input and lock hashes verified; new environment, 75/75 pytest, Static/Change Audit and Ruff passed. All 21 observations satisfy the accounting identity. Original and independent source.json and result.json were extracted from their separately downloaded archives and compared byte-for-byte: identical.
- [Independent artifact 16029816628](https://github.com/ochowei/quant-framework-1/actions/runs/47750395386/artifacts/16029816628), ZIP SHA-256 `2ec807b28e661e6342956ff903d517e9c83c9fc3a55c5f9497eed135d7d05b91`, 2685 bytes; execution.txt SHA-256 `3af1f9aa9b2ec33b4eeb46389a8c7a824e9395d5d246442ea4ecbd936e383ae0`. Retained private archive metadata confirms the identical ZIP hash. Original formal archive remains unchanged. Artifact expiration 2027-03-07 UTC.
- Gate 1 evidence from PR #7 (16 legal lifecycle and 12 negative cases, H01/A06, cleanup) remains available; original artifact 16028686305 was also copied to owner-controlled storage and the ZIP hash `00432a9e021f2fab2fa99c54e66b37de91ec443f35d7fb5b6c50fd7e28cfb922` verified after upload. Gate 2 passed after PR #9 merged and main CI 47750195009 passed.
- [Candidate shared CI 47750395250](https://github.com/ochowei/quant-framework-1/actions/runs/47750395250): PASS (75 tests, audit, Ruff). Gate 3 final closure still requires final PR review, merge and main CI; this record does not assert premature completion.

Remaining limitations: actual strategy performance, historical information availability, broader dataset licensing/coverage, and stochastic or specialized frameworks require research-specific validation. The reproduction uses the same class of hosted runner but a separate clean environment; it does not establish cross-OS portability. No private storage identifiers are committed.
