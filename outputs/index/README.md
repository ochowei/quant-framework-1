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
