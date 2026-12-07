# quant-framework-1

Minimal quantitative research repository for reusable frameworks, datasets, libraries, and standalone Python scripts.

## Layout

| Path | Purpose |
| --- | --- |
| `frameworks/` | Independent research and backtesting packages |
| `datasets/` | Dataset definitions, schemas, and immutable snapshot manifests |
| `libs/` | Shared Python modules |
| `scripts/` | Single-file executable Python research programs |
| `specs/` | Specification foundation and migration candidates |
| `features/` | Optional shared behavior acceptance scenarios |
| `outputs/local/` | Local run outputs (ignored by Git) |
| `outputs/index/` | Versioned indexes of preserved formal research results |

Research notes and long-form reports may live outside Git. The repository retains the information needed to reproduce formal research. Preserve actual snapshots and results with SHA-256 verification; no specific storage platform or location metadata is required. Keep private storage identifiers outside Git. See [AGENTS.md](AGENTS.md) for development and research conventions.

The [architecture specification](specs/architecture.md) and [specification standard](specs/specification-standard.md) are migration candidates. The existing [agent instructions](AGENTS.md) and [asset contract](docs/asset-contract.md) remain effective until authorized cutover.

## Setup

Install [uv](https://docs.astral.sh/uv/), then from the repository root:

```sh
uv python install 3.12
uv sync --locked
uv run --locked python tools/check_repo.py
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

The default Python version is 3.12. The repository includes a committed `uv.lock`. Use locked installs and runs for routine work. If dependencies intentionally change, run `uv lock`, review the updated lockfile, and submit it with `pyproject.toml` in the same PR. Independent frameworks may use their own `pyproject.toml` and lockfile. Do not force conflicting dependencies into one environment.

For a script using repository libraries, run from the repository root with `uv run --locked python -m scripts.<module_name>`. A standalone script with PEP 723 inline dependencies has its own environment; deliberately generate its script lockfile using `uv lock --script scripts/<name>.py`, then use `uv run --locked scripts/<name>.py` for routine runs.

## Scope of initialization

The initial layout and development conventions do not include a trading strategy, framework engine, downloaded dataset, or backtest result. Add assets as research needs arise.

## Repository skills and audit

The eight repo-local Skills live in .agents/skills/: manage-framework, manage-dataset, manage-lib, manage-script, audit-repo, manage-implementation-plan, manage-spec and run-experiment. Use the [agent entry point](AGENTS.md) for task routing. The complete manage-implementation-plan Skill remains the authoritative plan-document standard. The [asset contract](docs/asset-contract.md) and retained legacy instructions remain effective during migration. Formal changes use a branch and PR; no automatic merge. Read-only audits need no PR. Use the locked checker and applicable tests described by audit-repo; manual checks of licensing, provenance, private information and research correctness remain necessary.

For history-sensitive changes, use `uv run --locked python tools/check_repo.py --base <exact-base-commit>`. CI runs static structure/security checks, pinned result and Snapshot integrity checks, Change Audit, and static dependency checks. A missing base is not a verified Change Audit. Review actual data evidence and dynamic dependencies separately. See [asset contract](docs/asset-contract.md).
