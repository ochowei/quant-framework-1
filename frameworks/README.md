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
datasets:
  - id: us-etf-daily
    relation: uses
references: []
```

The README explains purpose, architecture, usage, entry points and limitations. Use independent environments when dependencies conflict. Update matching dataset reverse relationships when metadata changes; do not treat a declared relationship as proof of execution. Add no placeholder framework engine.
