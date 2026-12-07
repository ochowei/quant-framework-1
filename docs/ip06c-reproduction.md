# IP-06C independent reproduction

The original formal run is `push-47749231783-1`, recorded in `outputs/index/push-47749231783-1.yaml` (merged in PR #9). Do not modify that immutable index or its result.

The independent runner checks out the exact research commit `61a2b8803c1b574c7dec925b575aef751dbfb76e` in a fresh GitHub-hosted job, starts without a virtual environment, disables dependency caching, uses Python 3.12.16 and uv 0.13.13, and verifies both the original Snapshot bytes and locked dependencies. Only the output directory/execution ID changes. The primary result is deterministic; require the full result JSON SHA-256 to match the formal execution exactly. All original known-answer tests and audits are rerun. The regular PR CI checks the candidate against its actual base, including preservation of historical evidence.

Original evidence was retrieved from the retained owner-controlled archive before this run. The ZIP SHA-256 `364b02965bb8284509104c41e6b1a40b71cc541cc68044449e3270e8992e6bf9`, input SHA-256 `e6f74b163190525dc5b99634694c535f72bcfb12c8bb1cf78e35f2afb41af4b3`, result SHA-256 `5777e3cc52297d4062c7bc01a4787a230cba818b3f8807edd1105345a691e0a5`, and execution record were read from the retrieved archive and matched against the formal record. The private locator remains outside Git.

The second execution must have its own retained evidence. Record the CI run, result comparison, archive verification and final acceptance after actual execution. No change to the research question, data, calculation or acceptance standard. This checks reproducibility of the descriptive study, not predictive performance or point-in-time availability.
