# quant-framework-1

Minimal quantitative research repository for reusable frameworks, datasets, libraries, and standalone Python scripts.

## Layout

| Path | Purpose |
| --- | --- |
| `frameworks/` | Independent research and backtesting packages |
| `datasets/` | Dataset definitions, schemas, and immutable snapshot manifests |
| `libs/` | Shared Python modules |
| `scripts/` | Single-file executable Python research programs |
| `specs/` | Authoritative specifications |
| `features/` | Optional shared behavior acceptance scenarios |
| `outputs/local/` | Local run outputs (ignored by Git) |
| `outputs/index/` | Versioned indexes of preserved formal research results |

Research notes and long-form reports may live outside Git. The repository retains the information needed to reproduce formal research. Preserve actual snapshots and results with SHA-256 verification; no specific storage platform or location metadata is required. Keep private storage identifiers outside Git. See [AGENTS.md](AGENTS.md) for development and research conventions.

Under the current specification-driven contract, the [architecture specification](specs/architecture.md), [specification standard](specs/specification-standard.md) and domain Specs govern the repository. Use [AGENTS.md](AGENTS.md) for operation, the [contract index](docs/asset-contract.md) for navigation, and the non-normative [glossary](docs/glossary.md) for terminology references.

## Setup

Install [uv](https://docs.astral.sh/uv/), then from the repository root:

```sh
uv python install 3.13.5
uv sync --locked
uv run --locked python tools/check_repo.py
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

The current default Python version is CPython 3.13.5. The repository includes a committed `uv.lock`. Use locked installs and runs for routine work. If dependencies intentionally change, run `uv lock`, review the updated lockfile, and submit it with `pyproject.toml` in the same PR. Independent frameworks may use their own `pyproject.toml` and lockfile. Historical reproductions keep their pinned interpreter and lock. Do not force conflicting dependencies into one environment.

For a script using repository libraries, run from the repository root with `uv run --locked python -m scripts.<module_name>`. A standalone script with PEP 723 inline dependencies has its own environment; deliberately generate its script lockfile using `uv lock --script scripts/<name>.py`, then use `uv run --locked scripts/<name>.py` for routine runs.

## Scope of initialization

Add assets as actual research needs arise. The Treasury reproduction is a descriptive study, not a trading strategy or framework engine.

## Repository skills and audit

The eight repo-local Skills live in .agents/skills/: manage-framework, manage-dataset, manage-lib, manage-script, audit-repo, manage-implementation-plan, manage-spec and run-experiment. Use the [agent entry point](AGENTS.md) for task routing. The complete manage-implementation-plan Skill remains the authoritative plan-document standard. The [contract index](docs/asset-contract.md) links the Specs and historical sources. Formal changes use a branch and PR; no automatic merge. Read-only audits need no PR. Use the locked checker and applicable tests described by audit-repo; manual checks of licensing, provenance, private information and research correctness remain necessary.

For history-sensitive changes, use `uv run --locked python tools/check_repo.py --base <exact-base-commit>`. CI runs static structure/security checks, pinned result and Snapshot integrity checks, Change Audit, and static dependency checks. A missing base is not a verified Change Audit. Review actual data evidence and dynamic dependencies separately. See [verification](specs/repository/verification.md).
