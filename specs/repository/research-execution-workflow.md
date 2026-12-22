# Research execution workflow

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Provide a unified, reusable manual GitHub Actions execution mechanism for quantitative research studies so operators can run a dry run, exploration, or an explicitly authorized formal execution with pinned environments, distinct rights attestations, strict parameter validation, output integrity verification, and readable Actions Summaries without duplicating workflow logic, strategy implementations, or performance calculations. Formal execution is distinct from formal Result registration.

## Scope

Manual `workflow_dispatch` research study workflows, the shared `workflow_call` reusable workflow, its locked workflow execution helper, GitHub Actions Summary rendering, output manifest provenance, and temporary Artifact lifecycle for dry runs, exploration, and approved formal executions. Common execution controls are separate from each Study's frozen formal contract. Does not alter research strategy logic, Framework algorithms, Datasets, Snapshots, or Study-specific research design.

## Requirements

### REW-001 — Reusable workflow topology and entry-point separation

Each supported manual research study MUST have an independent `workflow_dispatch` workflow entry point that delegates execution to a single shared reusable workflow (`.github/workflows/reusable-research-study.yml`) triggered exclusively via `workflow_call` with no standalone manual trigger. The reusable workflow MUST run with minimal `contents: read` permissions, `actions/checkout@v6` with `persist-credentials: false` pinned to `github.sha`, locked CPython 3.13.5 via `uv sync --locked`, and a controlled `timeout-minutes` bound (defaulting to `45` minutes for existing studies and bounded within platform limits `<= 360` minutes via a typed `workflow_call` input), without interpolating `${{ inputs.* }}` directly inside `run:` shell commands. `Three-State Regime Study` MUST preserve compatibility with its existing `workflow_dispatch` inputs, defaults, and artifact naming prefix.

### REW-002 — Rights gating, dry-run isolation, and safe argument validation

Non-`dry_run` execution MUST separately verify `data_rights_confirmed` for use of the selected inputs and `publish_results_confirmed` whenever execution logs, summaries, or outputs are exposed to a broader public scope. The current public GitHub Actions entry points expose those surfaces and MUST require both attestations; formal classification or private result preservation MUST NOT bypass an applicable data-use restriction. `dry_run` MUST validate parameters and emit the resolved command preview without reading or processing real market prices, producing performance metrics, creating output directories, or uploading Artifacts. All user inputs MUST pass strict per-study allowlists, numeric/date/enum bounds, repository-confined regular-file resolution and SHA-256 verification for explicit calendars (rejecting `profile=all` with an explicit calendar), and `subprocess.run(..., shell=False)` argument vector construction with no shell interpolation.

### REW-003 — Study delegation without metric or strategy duplication

The unified execution mechanism MUST assign a unique execution ID (`github-<run_id>-<run_attempt>` in Actions), delegate exclusively to existing registered research Scripts (`scripts.three_state_regime_reproduction`, `scripts.static_rebalancing_study`, `scripts.volatility_targeting_study`, `scripts.gradual_sma_study`, `scripts.confidence_pilot_study`, `scripts.shmm_study`, `scripts.vard_study`, and future onboarded Scripts) whose defaults reproduce each study's original research matrix, and MUST NOT reimplement trading strategies, corporate-action handling, or portfolio performance metrics.

### REW-004 — Output integrity verification and unified provenance

After a non-dry-run Script execution, the runner MUST verify required study outputs against that Study's expected schema, row/strategy completeness, and internal SHA-256 checksums, failing closed on missing or corrupted outputs. It MUST exclusively create `workflow_manifest.json` inside the run's output directory without modifying existing Framework or Script output files, recording commit SHA, execution ID, validated inputs, exact command, Python and lockfile digests, Snapshot manifest and member hashes, the complete output file key set and SHA-256s, normalized execution mode (`exploration` or `formal_research`), rights attestation metadata, and methodological limitations. A formal manifest MUST record `result_registration_status: pending`; a formal workflow success MUST NOT imply that a formal Result has been registered.

### REW-005 — Actions Summary consistency and disclosure

The runner MUST append a Markdown summary to `GITHUB_STEP_SUMMARY` derived strictly from existing study output files without recalculating performance metrics, presenting execution settings, evaluation periods (`research`, historical `out_of_sample`/`oos`, `full` or fixed period), applicable study metrics (`annualized_twr`, `mdd`, `sharpe`, `calmar`, `xirr`, `final_equity`, `total_transaction_cost`, `trade_count`, and `mean_actual_nominal_exposure` where reported), applicable baseline/ablation/equal-exposure/equal-risk/Pareto summaries, key output SHA-256 digests, and calendar/PIT/OOS/exploration limitations; failures MUST write a concise sanitized error summary without exposing secrets.

### REW-006 — Temporary Artifact lifecycle and formal-result boundary

Non-`dry_run` executions MUST upload only the isolated `outputs/local/<asset>/<execution-id>/` directory as a run-specific Actions Artifact with `if-no-files-found: error` and a configurable retention policy within the workflow's accepted 1–90 day range, defaulting to 30 days; `dry_run` runs MUST skip Artifact upload. Actions Artifacts are temporary transfer evidence and MUST NOT be treated as permanent Results. The selected retention period MUST keep complete outputs available through required integrity verification, research analysis, and independent reproduction; if that window cannot be met, registration remains pending. After those gates pass, a Study MAY dispose of nonessential original outputs under a preservation range and cleanup condition defined before execution. Formal Results MUST follow RESULT-002 and RESULT-008–RESULT-010; external storage is optional and public records MUST NOT expose private storage locators.

### REW-007 — Explicit Study formal contract and Result lifecycle

The `formal_research` mode MUST be accepted only for a Study whose authoritative Study or Experiment Spec defines its frozen formal execution contract and whose study registry explicitly opts into that contract. The Study-specific contract MUST define the applicable inputs and parameter space, data and model versions, required outputs, candidate/status record, output-integrity checks, research acceptance and reproduction conditions, and predeclared retention/disposal range. The workflow MUST reject unregistered Studies and every request outside that Study's contract; it MUST NOT infer formal approval from rights attestations or from a successful workflow. The common REW contract MUST NOT define any Study-specific research parameters. A successful formal job records one execution with Result registration pending; only a separate verified Result registration under the Result Spec can complete the formal Result lifecycle.

## Acceptance Criteria

- REW-001: Method: pytest — Verify the ten-workflow topology, `workflow_call`-only reusable trigger, `workflow_dispatch` entry points, minimal permissions, locked CPython 3.13.5 setup, no `${{ inputs.* }}` interpolation in `run:` scripts, and `Three-State Regime Study` input compatibility.
- REW-002: Method: gherkin — Reject unauthorized non-dry-run executions, isolate dry-run execution without outputs or market-data processing, and reject out-of-repository calendars or invalid study parameters.
- REW-002: Method: pytest — Exercise per-study input allowlists, numeric/date/calendar bounds, path traversal and symlink rejection, SHA-256 verification, and `shell=False` command vector construction.
- REW-003: Method: pytest — Verify delegation to registered research Scripts with unique execution IDs, default matrix configurations, control skip-flag mapping, and absence of duplicate metric or strategy implementations.
- REW-004: Method: gherkin — Fail closed when required study outputs are missing or corrupted, and write a verified `workflow_manifest.json` with complete output hashes, mode-appropriate classification, and pending registration status for a formal run without mutating existing outputs.
- REW-004: Method: pytest — Verify study-specific output integrity checks and `workflow_manifest.json` contents across all four supported research studies.
- REW-005: Method: gherkin — Render the GitHub Actions Summary strictly from existing study output metrics, comparisons, diagnostics, and disclosures without recalculation.
- REW-005: Method: pytest — Verify summary rendering across all four studies, `oos`/`out_of_sample` normalization, null formatting, matrix summaries, limitation disclosures, and sanitized failure summaries.
- REW-006: Method: pytest — Verify `upload-artifact@v6` configuration (`if-no-files-found: error`, 30-day default retention, `dry_run` exclusion), isolated `outputs/local/<asset>/<execution-id>/` pathing, and absence of `contents: write`.
- REW-006: Method: manual-review — Inspect actual Artifact retention, complete-output availability through required validation/analysis/reproduction, predeclared disposal conditions, and the separate RESULT registration state; no external storage is required by this common contract.
- REW-007: Method: gherkin — Reject a formal request for a Study without an explicit formal contract or outside its registered contract, and keep a successful formal execution unregistered until RESULT acceptance is complete.
- REW-007: Method: pytest — Verify canonical execution modes, compatibility of existing exploration modes, explicit Study opt-in, and dispatch to Study-specific formal validation without common REW parameters.
- REW-007: Method: manual-review — Compare each formal-capable Study registry entry with its authoritative fixed Study or Experiment Spec and review actual Result registration evidence separately from workflow success.

Criteria are acceptance obligations, not claims of execution. Automated checks must be paired with actual GitHub Actions workflow execution and review.

## Dependencies

- [Repository Architecture Specification](../architecture.md) and [Specification Standard](../specification-standard.md).
- [Asset](asset.md), [Dependency](dependency.md), [Experiment](experiment.md), [Result](result.md), [Verification](verification.md), and [Governance](governance.md) Repository Specs.
- [Selective Prediction Spec](../../frameworks/selective-prediction/specs/selective-prediction.md) (`SP-053`–`SP-074`) defines the research strategies, runners, output schemas, and the Study-specific Two-Stage formal contract delegated to by this workflow.

## Non-goals

Automatic scheduled research runs, hyperparameter optimization, altering research strategy logic or historical conclusions, committing temporary single-run outputs to `main`, or promoting a successful formal workflow execution to a registered Result without the required separate verification.
