# quant-framework-1

Minimal quantitative research repository for reusable frameworks, datasets, libraries, and standalone Python scripts.

## Layout

| Path | Purpose |
| --- | --- |
| `frameworks/` | Independent research and backtesting packages |
| `datasets/` | Dataset definitions, schemas, and immutable snapshot manifests |
| `libs/` | Shared Python modules |
| `scripts/` | Single-file executable Python research programs |
| `outputs/local/` | Local run outputs (ignored by Git) |
| `outputs/index/` | Versioned indexes of archived formal research results |

Research notes and long-form reports may live outside Git. The repository retains the information needed to reproduce formal research. See [AGENTS.md](AGENTS.md) for development and research conventions.

## Setup

Install [uv](https://docs.astral.sh/uv/), then from the repository root:

```sh
uv python install 3.12
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

The default Python version is 3.12. Commit the generated `uv.lock`; once it exists, use `uv sync --locked` for reproducible setup. Independent frameworks may use their own `pyproject.toml` and lockfile. Do not force conflicting dependencies into one environment.

For a script using repository libraries, run from the repository root with `uv run python -m scripts.<module_name>`. A standalone script with PEP 723 inline dependencies may instead use `uv run scripts/<name>.py`.

## Scope of initialization

The initial layout and development conventions do not include a trading strategy, framework engine, downloaded dataset, or backtest result. Add assets as research needs arise.
