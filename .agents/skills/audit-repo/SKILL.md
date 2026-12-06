---
name: audit-repo
description: Audit repository structure, Framework and Dataset metadata, Snapshot manifests, bidirectional links, Lib and Script reference paths, and Python quality checks; report violations without mutating assets.
---

# audit-repo

Read AGENTS.md and docs/asset-contract.md. From repository root run:

```sh
uv sync --locked
uv run --locked python tools/check_repo.py
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
```

The checker is read-only and returns nonzero for structural/metadata violations. Review path-qualified errors. Inspect Git diff and manually assess dependency direction, actual data availability, licensing, private references, snapshot immutability/lineage, execution evidence and research bias. Static checks do not establish these properties. Check independent Framework lockfiles/tests in their own environments when affected. Report failures and unverified checks separately. Do not fix, delete or publish anything unless requested. If asked to fix, use the matching asset maintenance skill and re-run the audit. Submit formal fixes through a branch and PR under AGENTS.md; never merge automatically. A read-only audit requires no PR.

IP-05A: inspect both blocking errors and separate REVIEW findings for possible private links. The checker scans tracked candidate paths; review untracked additions before staging/pushing. Static audit does not verify remote access or installed Framework dependencies. Never paste credential values into reports.
