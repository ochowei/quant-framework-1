# Formal result indexes

Local outputs belong under `outputs/local/<asset>/<execution-id>/`, which is ignored by Git. Preserve formal results in an immutable ZIP archive in private external storage, with a small Git-tracked index.

Illustrative index fields (placeholders, not a real run):

```yaml
asset: scripts/example.py
git_commit: "<commit>"
execution_id: "<unique-id>"
datasets:
  - id: "<dataset-id>"
    snapshot: "<snapshot-id>"
command: "<execution-command>"
storage:
  provider: google-drive
  locator: "<file-id>"
sha256: "<sha256>"
```

Only register a real archive after verifying its content and hash. Include execution parameters, environment, applicable seeds, validation rules, performance, complete candidate search and failed runs in the archive. Preserve the original result. Do not publish private storage identifiers or links in a public repository.
