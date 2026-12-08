# Formal result indexes

Local outputs belong under `outputs/local/<asset>/<execution-id>/`, which is ignored by Git. Preserve complete formal results without overwriting earlier results, with a small Git-tracked index. No archive format, storage platform or location metadata field is mandated.

Illustrative index fields (placeholders, not a real run):

```yaml
asset: scripts/example.py
git_commit: "<commit>"
execution_id: "<unique-id>"
datasets:
  - id: "<dataset-id>"
    snapshot: "<snapshot-id>"
command: "<execution-command>"
sha256: "<sha256>"
```

Only register actual results after verifying their content and hash. Retain execution parameters, environment, applicable seeds, validation rules, performance, complete candidate search and failed runs. Ensure authorized researchers can retrieve the preserved evidence without relying on chat history. Preserve the original result. Do not publish private storage identifiers or links in a public repository.

Store each formal index as a flat `.yaml` file; execution_id must be unique. Use the full Git commit containing the actual asset and all referenced Snapshot manifests; use an empty datasets list only if no dataset was used. The checker resolves references at that historical commit. Existing index bytes are immutable under Change Audit; add a new index for a correction. Run with `--base <exact-base-commit>` to validate changes. See [the Result contract](../../specs/repository/result.md) and [verification](../../specs/repository/verification.md) for validation limits.
