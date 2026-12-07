# IP-07D pilot evidence (non-normative)

The approved development pilot is limited to SPEC-009 and SNAP-014. The legacy authority and historical records remain effective. These are engineering verification results, not research results or final migration acceptance.

## SPEC-009 true TDD

- Baseline: C merge `4d5424cc8a9d014ddcc492ef3b3a0823a5450209`, 79 existing tests.
- Red: test-first commit `fd3193c36641b7c6b91556e475c740b760d92636`, [CI 47784544859](https://github.com/ochowei/quant-framework-1/actions/runs/47784544859), job 146511385314. Command: `uv run --locked pytest`. Four expected assertion failures, 80 passed. Duplicate definitions across files, a retired identity, same-file duplicate and Dataset-local versus shared duplicate were not reported. The legal-reference/example case passed. No setup or syntax failure.
- Green: implementation commit `9572eb09d69397f2f06cf337417c42f9e4586328`, [CI 47784759860](https://github.com/ochowei/quant-framework-1/actions/runs/47784759860), job 146512102645. The same tests executed: 84 passed. Static Audit, Change Audit and Ruff lint passed; formatting failed on a long regular expression. Formatting was corrected without weakening assertions.
- Minimal uniqueness implementation recognizes canonical requirement headings in permitted shared/asset-local Markdown Spec locations, ignores fenced/quoted examples and references, and reports both source locations. Retired IDs remain definitions. No comprehensive grammar/retirement-history/reference/traceability validator is claimed.

## Tool candidate

- Selected pytest-bdd 9.0.1; existing locked pytest 9.2.0 retained, CPython 3.12 and uv 0.13.13. Candidate selection considered documented compatibility with pytest 9.2.0.
- [Hosted lock generation 47785069064](https://github.com/ochowei/quant-framework-1/actions/runs/47785069064), job 146513137317: `uv lock --python 3.12`, `uv sync --locked`, installed version inspection and SHA-256. Reconstructed the actual generated lock bytes from public runner logs, not by hand. SHA-256: `7dbeb48ddec42d25aabf9fabb044f46423a93fe3624e94b9a5045c37c9938f5e`.
- Temporary lock-generation workflow was removed from the candidate tree. Normal CI was never disabled; its dependency-mismatch failure during temporary resolution is not TDD Red.

## SNAP-014 BDD characterization

- [Feature](../features/repository/snapshot-immutability.feature) declares three scenarios: reject registered hash overwrite, accept new Snapshot ID with unchanged original manifest, reject changing the original Dataset version.
- Uses existing history fixtures and the real Change Audit. Manifest hashes and records are controlled fixture values; these scenarios do not verify externally stored Snapshot bytes.
- Feature, Rule and Scenario tags are converted with the pytest-bdd tag hook; the pilot guard independently resolves expected tags using the Gherkin parser (provided by the locked pytest-bdd dependency tree). Direct pytest markers also support multiple IDs.
- Root CI runs `uv run --locked pytest --strict-markers --verify-pilot-scenarios`. The opt-in guard compares the declared pilot scenarios to actual starts and passing call reports, failing when an expected Scenario is not started or does not pass. Undefined steps fail normally. Two subprocess regression tests prove missing binding and undefined step return nonzero. The guard is scoped to this single Feature and distinct non-outline scenarios; generalized collection and traceability are E-stage work.
- [Integrated behavior CI 47785431068](https://github.com/ochowei/quant-framework-1/actions/runs/47785431068), job 146514387369: actual lock SHA matched; 3/3 pilot scenarios passed, 89 total tests passed; static/change audit and lint passed; Ruff formatting flagged the pilot guard and was corrected.

No genuine Red is claimed for the BDD characterization of existing behavior. No real Framework is registered, so independent Framework environment execution and generalized Scenario Outline collection are not established by this pilot. No final cutover, external data verification, research validity, or repository-wide traceability PASS is claimed. Final candidate CI and human merge/main CI are required separately.
