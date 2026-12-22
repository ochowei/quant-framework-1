# Formal result indexes

Local outputs belong under `outputs/local/<asset>/<execution-id>/`, which is ignored by Git. A formal Result is a small Git-tracked record of conclusions, candidate/job statuses, pinned conditions, and necessary acceptance evidence. Full execution outputs remain available until integrity checks, analysis, and required independent reproduction finish; after that, nonessential files may be discarded under the predeclared Study plan. No external storage service is required.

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

New records use `schema_version: 2`. Their `result_record` contains the concise findings, hypothesis statuses, full candidate configuration/status list, pinned execution conditions, and independent-reproduction evidence. The top-level `sha256` is the SHA-256 of canonical UTF-8 JSON for `result_record`, and `sha256_scope` is `result_record_canonical_json_v1`. Legacy records retain their original bytes and hash meaning.

The v2 `execution_evidence` records the exact execution-manifest hash and each manifest-listed output path, original hash, integrity-verification status, disposition, and retrievability. A discarded output is marked `discarded_after_required_gates` and `retrievable: false`; its hash identifies the former bytes but does not make them downloadable. A retained file must actually be saved and retrieval-verified. Do not publish private storage locators.

Store each formal index as a flat `.yaml` file; execution_id must be unique. Use the full Git commit containing the actual asset and all referenced Snapshot manifests; use an empty datasets list only if no dataset was used. The checker resolves references at that historical commit. Existing index bytes are immutable under Change Audit; add a new index for a correction. Run with `--base <exact-base-commit>` to validate changes. Apply existing Repository and hosting capacity limits; this mechanism adds no numeric limit or external-storage mandate. See [the Result contract](../../specs/repository/result.md) and [verification](../../specs/repository/verification.md) for validation limits.
