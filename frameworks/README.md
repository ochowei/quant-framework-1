# Frameworks

Each framework has a stable ID and an independent package/environment where needed.

Typical structure:

```text
<framework-id>/
  README.md
  framework.yaml
  pyproject.toml
  uv.lock
  src/<package_name>/
  tests/
  examples/    # optional
```

Example metadata (illustrative only; these assets are not registered yet):

```yaml
id: portfolio-backtest
version: "0.1.0"
description: Portfolio backtesting
entrypoint: "uv run python -m portfolio_backtest" # illustrative command
datasets:
  - id: us-etf-daily
    relation: uses
references: []
```

Record an actual launch command in optional `entrypoint` for executable frameworks, relative to the framework root; library-only frameworks may omit it. The README explains purpose, architecture, usage, entry points and limitations. Use independent environments when dependencies conflict. Update matching dataset reverse relationships when metadata changes; do not treat a declared relationship as proof of execution. Add no placeholder framework engine.
