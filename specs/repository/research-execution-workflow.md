# Research execution workflow

Spec category: Repository

Authority status: EFFECTIVE on main.

## Objective

Provide a unified, reusable Research Execution Workflow for quantitative research studies so operators can use a manual GitHub Actions entry point or, where a Study explicitly opts in, the same locked REW helper directly. The workflow supports dry runs, exploration, and explicitly authorized formal execution with pinned environments, distinct rights attestations, strict parameter validation, output integrity verification, and readable execution summaries without duplicating workflow logic, strategy implementations, or performance calculations. Formal execution is distinct from formal Result registration.

## Scope

Manual `workflow_dispatch` study workflows, the shared `workflow_call` workflow, the locked `tools.research_workflow run` helper, channel-aware output manifest provenance, GitHub Actions Summary rendering, direct-runner stdout summaries, and Actions Artifact lifecycle. A Study may opt into direct formal execution in its authoritative frozen contract. Direct execution uses the same validation, rights gates, Script delegation, output verification, and manifest generation as Actions. It creates no Actions Artifact and MUST keep output files in a persistent, accessible workspace through required integrity, analysis, reproduction, and Result review gates. Common execution controls remain separate from Study-specific research design. Does not alter research strategy logic, Framework algorithms, Datasets, or Snapshots.

## Requirements

### REW-001 — Reusable workflow topology and entry-point separation

Each supported manual research study MUST have an independent `workflow_dispatch` workflow entry point that delegates execution to a single shared reusable workflow (`.github/workflows/reusable-research-study.yml`) triggered exclusively via `workflow_call` with no standalone manual trigger. The reusable workflow MUST run with minimal `contents: read` permissions, `actions/checkout@v6` with `persist-credentials: false` pinned to `github.sha`, locked CPython 3.13.5 via `uv sync --locked`, and a controlled `timeout-minutes` bound (defaulting to `45` minutes for existing studies and bounded within platform limits `<= 360` minutes via a typed `workflow_call` input), without interpolating `${{ inputs.* }}` directly inside `run:` shell commands. `Three-State Regime Study` MUST preserve compatibility with its existing `workflow_dispatch` inputs, defaults, and artifact naming prefix.

### REW-002 — Rights gating, dry-run isolation, and safe argument validation

Non-`dry_run` execution MUST separately verify `data_rights_confirmed` for use of the selected inputs and `publish_results_confirmed` whenever execution logs, summaries, or outputs are exposed to a broader public scope. The current public GitHub Actions entry points expose those surfaces and MUST require both attestations; formal classification or private result preservation MUST NOT bypass an applicable data-use restriction. `dry_run` MUST validate parameters and emit the resolved command preview without reading or processing real market prices, producing performance metrics, creating output directories, or uploading Artifacts. All user inputs MUST pass strict per-study allowlists, numeric/date/enum bounds, repository-confined regular-file resolution and SHA-256 verification for explicit calendars (rejecting `profile=all` with an explicit calendar), and `subprocess.run(..., shell=False)` argument vector construction with no shell interpolation.

### REW-003 — Study delegation without metric or strategy duplication

The unified execution mechanism MUST assign a unique execution ID (`github-<run_id>-<run_attempt>` in Actions and a collision-resistant `local-...` ID for direct execution), delegate exclusively to existing registered research Scripts (`scripts.three_state_regime_reproduction`, `scripts.static_rebalancing_study`, `scripts.volatility_targeting_study`, `scripts.gradual_sma_study`, `scripts.confidence_pilot_study`, `scripts.shmm_study`, `scripts.vard_study`, and future onboarded Scripts, including the rolling paper simulation Script) whose defaults reproduce each study's original research matrix, and MUST NOT reimplement trading strategies, corporate-action handling, or portfolio performance metrics.

### REW-004 — Output integrity verification and unified provenance

After a non-dry-run Script execution, the runner MUST verify required study outputs against that Study's expected schema, row/strategy completeness, and internal SHA-256 checksums, failing closed on missing or corrupted outputs. It MUST refuse to reuse a nonempty execution output directory. It MUST exclusively create `workflow_manifest.json` inside the run's output directory without modifying existing Framework or Script output files, recording commit SHA, execution ID, validated inputs, exact command, Python and lockfile digests, Snapshot manifest and member hashes (or, for an explicitly specified rolling exploration, verified ephemeral source manifest and normalized member hashes without claiming registered Snapshots), the complete output file key set and SHA-256s, normalized execution mode (`exploration` or `formal_research`), execution channel (`github_actions` or `direct_rew_runner`), rights attestation metadata, and methodological limitations. GitHub run fields and Artifact metadata MUST be populated only for Actions; a direct manifest MUST use null values for those fields and identify its repository-relative output directory. A formal manifest MUST record `result_registration_status: pending`; a formal workflow success MUST NOT imply that a formal Result has been registered.

### REW-005 — Actions Summary consistency and disclosure

The runner MUST derive a Markdown summary strictly from existing study output files without recalculating performance metrics, presenting execution settings, evaluation periods (`research`, historical `out_of_sample`/`oos`, `full` or fixed period), applicable study metrics (`annualized_twr`, `mdd`, `sharpe`, `calmar`, `xirr`, `final_equity`, `total_transaction_cost`, `trade_count`, and `mean_actual_nominal_exposure` where reported), applicable baseline/ablation/equal-exposure/equal-risk/Pareto summaries, key output SHA-256 digests, and calendar/PIT/OOS/exploration limitations. Actions execution MUST append it to `GITHUB_STEP_SUMMARY`; direct execution MUST print it to stdout. Failures MUST write a concise sanitized error summary to the channel's summary surface without exposing secrets.

### REW-006 — Temporary Artifact lifecycle and formal-result boundary

Actions non-`dry_run` executions MUST upload only the isolated `outputs/local/<asset>/<execution-id>/` directory as a run-specific Actions Artifact with `if-no-files-found: error` and a configurable retention policy within the workflow's accepted 1–90 day range, defaulting to 30 days; `dry_run` runs MUST skip Artifact upload. Direct executions MUST create no Actions Artifact and MUST keep complete outputs retrievable in a persistent workspace through integrity verification, research analysis, independent reproduction, and any required Result review; the Study's execution preflight MUST verify that workspace capacity and access window are sufficient. Actions Artifacts are temporary transfer evidence and MUST NOT be treated as permanent Results. If the applicable retention or workspace access window cannot be met, registration remains pending. After required gates pass, a Study MAY dispose of nonessential original outputs under a preservation range and cleanup condition defined before execution. Formal Results MUST follow RESULT-002 and RESULT-008–RESULT-010; external storage is optional and public records MUST NOT expose private storage locators.

### REW-007 — Explicit Study formal contract and Result lifecycle

The `formal_research` mode MUST be accepted only for a Study whose authoritative Study or Experiment Spec defines its frozen formal execution contract and whose study registry explicitly opts into that contract and declares its allowed execution channels. Direct execution MUST be rejected unless the Study explicitly opts into `direct_rew_runner`. The Study-specific contract MUST define the applicable inputs and parameter space, data and model versions, required outputs, candidate/status record, output-integrity checks, research acceptance and reproduction conditions, and predeclared retention/disposal range. The workflow MUST reject unregistered Studies and every request outside that Study's contract; it MUST NOT infer formal approval from rights attestations or from a successful workflow. The common REW contract MUST NOT define any Study-specific research parameters. A successful formal job records one execution with Result registration pending; only a separate verified Result registration under the Result Spec can complete the formal Result lifecycle.

## Acceptance Criteria

- REW-001: Method: pytest — Verify the registered workflow topology, `workflow_call`-only reusable trigger, `workflow_dispatch` entry points, minimal permissions, locked CPython 3.13.5 setup, no `${{ inputs.* }}` interpolation in `run:` scripts, and `Three-State Regime Study` input compatibility.
- REW-002: Method: gherkin — Reject unauthorized non-dry-run executions, isolate dry-run execution without outputs or market-data processing, and reject out-of-repository calendars or invalid study parameters.
- REW-002: Method: pytest — Exercise per-study input allowlists, numeric/date/calendar bounds, path traversal and symlink rejection, SHA-256 verification, and `shell=False` command vector construction.
- REW-003: Method: pytest — Verify delegation to registered research Scripts with unique execution IDs, default matrix configurations, control skip-flag mapping, and absence of duplicate metric or strategy implementations.
- REW-004: Method: gherkin — Fail closed when required study outputs are missing or corrupted, and write a verified `workflow_manifest.json` with complete output hashes, mode-appropriate classification, and pending registration status for a formal run without mutating existing outputs.
- REW-004: Method: pytest — Verify study-specific output integrity checks, non-reuse of output directories, and channel-accurate `workflow_manifest.json` contents for Actions and opted-in direct execution.
- REW-005: Method: gherkin — Render the GitHub Actions Summary strictly from existing study output metrics, comparisons, diagnostics, and disclosures without recalculation.
- REW-005: Method: pytest — Verify output-derived summary rendering to `GITHUB_STEP_SUMMARY` or direct-runner stdout, `oos`/`out_of_sample` normalization, null formatting, matrix summaries, limitation disclosures, and sanitized failure summaries.
- REW-006: Method: pytest — Verify `upload-artifact@v6` configuration (`if-no-files-found: error`, 30-day default retention, `dry_run` exclusion), isolated `outputs/local/<asset>/<execution-id>/` pathing, and absence of `contents: write`.
- REW-006: Method: manual-review — Inspect actual Actions Artifact retention or direct workspace capacity/access through required validation/analysis/reproduction, predeclared disposal conditions, and the separate RESULT registration state; no external storage is required by this common contract.
- REW-007: Method: gherkin — Reject a formal request for a Study without an explicit formal contract or outside its registered contract, and keep a successful formal execution unregistered until RESULT acceptance is complete.
- REW-007: Method: pytest — Verify canonical execution modes, compatibility of existing exploration modes, explicit Study and channel opt-in, and dispatch to Study-specific formal validation without common REW parameters.
- REW-007: Method: manual-review — Compare each formal-capable Study registry entry with its authoritative fixed Study or Experiment Spec and review actual Result registration evidence separately from workflow success.

Criteria are acceptance obligations, not claims of execution. Automated checks must be paired with actual GitHub Actions workflow execution and review.

## Dependencies

- [Repository Architecture Specification](../architecture.md) and [Specification Standard](../specification-standard.md).
- [Asset](asset.md), [Dependency](dependency.md), [Experiment](experiment.md), [Result](result.md), [Verification](verification.md), and [Governance](governance.md) Repository Specs.
- [Selective Prediction Spec](../../frameworks/selective-prediction/specs/selective-prediction.md) (`SP-053`–`SP-074`) defines the research strategies, runners, output schemas, and the Study-specific Two-Stage formal contract delegated to by this workflow.

## Non-goals

Automatic scheduled research runs, hyperparameter optimization, altering research strategy logic or historical conclusions, committing temporary single-run outputs to `main`, or promoting a successful formal workflow execution to a registered Result without the required separate verification.
