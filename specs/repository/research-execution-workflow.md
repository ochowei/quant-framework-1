# Research execution workflow

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Provide a unified, reusable manual GitHub Actions execution mechanism for quantitative research studies so operators can rerun registered research Scripts with pinned environments, rights gating, parameter validation, output integrity verification, readable Actions Summaries, and explicitly classified exploratory or formal execution evidence without duplicating workflow logic, strategy implementations, or performance calculations.

## Scope

Manual `workflow_dispatch` research study workflows, the shared `workflow_call` reusable research workflow, its locked workflow execution helper, GitHub Actions Summary rendering, output manifest provenance, and temporary Artifact lifecycle for exploratory and approved formal executions. Does not alter research strategy logic, Framework algorithms, Datasets, Snapshots, or formal result indexing and preservation (`RESULT-001`–`RESULT-008`).

## Requirements

### REW-001 — Reusable workflow topology and entry-point separation

Each supported manual research study MUST have an independent `workflow_dispatch` workflow entry point that delegates execution to a single shared reusable workflow (`.github/workflows/reusable-research-study.yml`) triggered exclusively via `workflow_call` with no standalone manual trigger. The reusable workflow MUST run with minimal `contents: read` permissions, `actions/checkout@v6` with `persist-credentials: false` pinned to `github.sha`, locked CPython 3.13.5 via `uv sync --locked`, and a controlled `timeout-minutes` bound (defaulting to `45` minutes for existing studies and bounded within platform limits `<= 360` minutes via a typed `workflow_call` input), without interpolating `${{ inputs.* }}` directly inside `run:` shell commands. `Three-State Regime Study` MUST preserve compatibility with its existing `workflow_dispatch` inputs, defaults, and artifact naming prefix.

### REW-002 — Rights gating, dry-run isolation, and safe argument validation

Non-`dry_run` execution MUST reject any run unless both `data_rights_confirmed` and `publish_results_confirmed` are `true`. `dry_run` MUST validate parameters and emit the resolved command preview without reading or processing real market prices, producing performance metrics, creating output directories, or uploading Artifacts. All user inputs MUST pass strict per-study allowlists, numeric/date/enum bounds, repository-confined regular-file resolution and SHA-256 verification for explicit calendars (rejecting `profile=all` with an explicit calendar), and `subprocess.run(..., shell=False)` argument vector construction with no shell interpolation.

### REW-003 — Study delegation without metric or strategy duplication

The unified execution mechanism MUST assign a unique execution ID (`github-<run_id>-<run_attempt>` in Actions), delegate exclusively to existing registered research Scripts (`scripts.three_state_regime_reproduction`, `scripts.static_rebalancing_study`, `scripts.volatility_targeting_study`, `scripts.gradual_sma_study`, `scripts.confidence_pilot_study`, `scripts.shmm_study`, `scripts.vard_study`, and future onboarded Scripts) whose defaults reproduce each study's original research matrix, and MUST NOT reimplement trading strategies, corporate-action handling, or portfolio performance metrics.

### REW-004 — Output integrity verification and unified provenance

After Script execution, the runner MUST verify required study outputs against each study's expected schema, row/strategy completeness, non-empty equity/trade files, and internal SHA-256 checksums, failing closed on missing or corrupted outputs. It MUST exclusively create `workflow_manifest.json` inside the run's output directory without modifying existing Framework or Script output files, recording commit SHA, execution ID, validated inputs, exact command, Python and lockfile digests, Snapshot manifest and member hashes, output file SHA-256s, a mode-appropriate `classification` (`exploration` or `formal`), rights attestation metadata, and methodological limitations. A formal classification MUST be available only through the explicitly selected, approved formal mode for the registered Two-Stage study; rights attestations alone MUST NOT promote an exploratory run.

### REW-005 — Actions Summary consistency and disclosure

The runner MUST append a Markdown summary to `GITHUB_STEP_SUMMARY` derived strictly from existing study output files without recalculating performance metrics, presenting execution settings, evaluation periods (`research`, historical `out_of_sample`/`oos`, `full` or fixed period), applicable study metrics (`annualized_twr`, `mdd`, `sharpe`, `calmar`, `xirr`, `final_equity`, `total_transaction_cost`, `trade_count`, and `mean_actual_nominal_exposure` where reported), applicable baseline/ablation/equal-exposure/equal-risk/Pareto summaries, key output SHA-256 digests, and calendar/PIT/OOS/exploration limitations; failures MUST write a concise sanitized error summary without exposing secrets.

### REW-006 — Temporary Artifact lifecycle and formal-result boundary

Non-`dry_run` executions MUST upload only the isolated `outputs/local/<asset>/<execution-id>/` directory as a run-specific Actions Artifact with `if-no-files-found: error` and a configurable retention policy defaulting to 30 days, while `dry_run` runs MUST skip Artifact upload. Actions Artifacts are temporary transfer evidence and MUST NOT be treated as durable formal preservation. Exploratory workflow runs MUST remain distinct from formal `EXP-011`–`EXP-013` and `RESULT-001`–`RESULT-008` obligations. A formal-mode run MUST be preserved in an authorized durable location with complete outputs and execution evidence, indexed under `RESULT-001`–`RESULT-008`, before the formal result is considered complete; public indexes MUST NOT expose private storage locators.

### REW-007 — Fixed formal Two-Stage job contract

The `formal_research` mode MUST be restricted to `two_stage_study` and MUST reject inputs outside its approved job-level research matrix: one instrument/protocol pair from SPY or QQQ with E1/E2/E3 or ^GSPC with E2/E3; exactly one seed from 17/18/19; inference batch size 64; and 5,000 bootstrap resamples. M2 primary parameters MUST be learning rate 0.0003 and weight decay 0.01 for every seed; the sole sensitivity combination, learning rate 0.0005 and weight decay 0.0001, MUST be allowed only for seed 17. All other script-fixed study parameters MUST remain at the frozen Script defaults. This workflow mode records one matrix job and MUST NOT imply that the full study matrix has completed.

## Acceptance Criteria

- REW-001: Method: pytest — Verify the ten-workflow topology, `workflow_call`-only reusable trigger, `workflow_dispatch` entry points, minimal permissions, locked CPython 3.13.5 setup, no `${{ inputs.* }}` interpolation in `run:` scripts, and `Three-State Regime Study` input compatibility.
- REW-002: Method: gherkin — Reject unauthorized non-dry-run executions, isolate dry-run execution without outputs or market-data processing, and reject out-of-repository calendars or invalid study parameters.
- REW-002: Method: pytest — Exercise per-study input allowlists, numeric/date/calendar bounds, path traversal and symlink rejection, SHA-256 verification, and `shell=False` command vector construction.
- REW-003: Method: pytest — Verify delegation to registered research Scripts with unique execution IDs, default matrix configurations, control skip-flag mapping, and absence of duplicate metric or strategy implementations.
- REW-004: Method: gherkin — Fail closed when required study outputs are missing or corrupted, and write a verified `workflow_manifest.json` with provenance hashes and mode-appropriate classification without mutating existing outputs.
- REW-004: Method: pytest — Verify study-specific output integrity checks and `workflow_manifest.json` contents across all four supported research studies.
- REW-005: Method: gherkin — Render the GitHub Actions Summary strictly from existing study output metrics, comparisons, diagnostics, and disclosures without recalculation.
- REW-005: Method: pytest — Verify summary rendering across all four studies, `oos`/`out_of_sample` normalization, null formatting, matrix summaries, limitation disclosures, and sanitized failure summaries.
- REW-006: Method: pytest — Verify `upload-artifact@v6` configuration (`if-no-files-found: error`, 30-day default retention, `dry_run` exclusion), isolated `outputs/local/<asset>/<execution-id>/` pathing, and absence of `contents: write`.
- REW-006: Method: manual-review — Inspect live GitHub Actions runs, uploaded Artifacts, retention policy, and formal-preservation separation under `RESULT-001`–`RESULT-008`.
- REW-007: Method: gherkin — Reject missing rights attestations and unsupported formal-mode studies; classify a valid formal Two-Stage matrix job as formal.
- REW-007: Method: pytest — Verify accepted and rejected fixed job parameters, including the GSPC/E1 exclusion and seed-17-only M2 sensitivity.

Criteria are acceptance obligations, not claims of execution. Automated checks must be paired with actual GitHub Actions workflow execution and review.

## Dependencies

- [Repository Architecture Specification](../architecture.md) and [Specification Standard](../specification-standard.md).
- [Asset](asset.md), [Dependency](dependency.md), [Experiment](experiment.md), [Result](result.md), [Verification](verification.md), and [Governance](governance.md) Repository Specs.
- [Selective Prediction Spec](../../frameworks/selective-prediction/specs/selective-prediction.md) (`SP-053`–`SP-073`) defines the research strategies, runners, and output schemas delegated to by this workflow, including the Two-Stage formal matrix contract.

## Non-goals

Automatic scheduled research runs, hyperparameter optimization, altering research strategy logic or historical conclusions, committing single-run outputs to `main`, or replacing formal Experiment preservation (`outputs/index/`) with temporary Actions Artifacts.
