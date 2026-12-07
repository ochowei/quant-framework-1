# Asset contract

This is the initial machine-checkable subset of AGENTS.md. It does not replace research integrity or manual review. No registry service is required.

## Layout and metadata

- Frameworks: one folder per stable ID with README.md, framework.yaml, pyproject.toml, uv.lock, src/ and tests/. Examples are optional. Use the folder name as ID (lowercase letters, digits, hyphens or underscores). Metadata requires id, description, datasets and references; version is optional. Optional entrypoint is a nonempty string containing the actual launch command (from the framework root); executable frameworks must document it, library-only frameworks may omit it. The checker validates its type, not executability. Relationship entries use id and relation.
- Datasets: one folder per stable ID; dataset.yaml requires id, version, description, frequency, timezone, format, sources, frameworks and references. sources is a nonempty list of mappings with unique id and provider. Optional schema.yaml describes columns; optional snapshots/ contains YAML manifests (one per snapshot ID); no actual data is required at registration. Dataset metadata also requires price_adjustment, availability and schema, as specified below.
- A snapshot manifest requires id (matching filename stem), dataset_version, source_id (registered source), acquired_at (timezone-aware ISO timestamp), coverage.start/end, sha256 (64 hex digits), validation.integrity and validation.point_in_time. Use passed, failed or unverified for validation values. Coverage uses ISO dates or timestamps; preserve original version metadata, even after a definition changes. For multiple files, record member paths and hashes; for derived data, record upstream snapshot IDs, code commit, parameters and transformation. The structural checks and remaining manual evidence requirements are defined in IP-05B below. Storage location details are not required manifest fields; no provider, archive format, storage ID or locator convention is prescribed. Preserve access to the exact content and verify hashes; never publish private storage identifiers.
- Framework datasets relation uses/produces/supports maps to Dataset frameworks relation used-by/produced-by/supported-by respectively. Both lists must contain matching pairs; no dangling IDs or duplicates. The Framework side is authoritative.
- Libs: .py modules or package directories with __init__.py; no cyclic or reverse dependencies. Scripts: individual .py files directly under scripts/. README.md, AGENTS.md and references.yaml are permitted directory support files. A script can be executable via module invocation or directly; do not require a specific main-guard style.
- References: framework/dataset references is a list of mappings; libs/references.yaml and scripts/references.yaml are mappings from asset-relative path to such a list. Each entry requires title and locator; type, relation, version are optional; type obsidian also requires vault. No absolute or escaping paths as asset keys. Only existing Lib/Script paths can be indexed. Private references belong outside the public repo.
- Formal result indexes are historical evidence. Never remove them merely because current assets were renamed/deleted; preserve exact commit and snapshot references. Record the execution ID, asset path, command, exact dataset snapshots, and result SHA-256, and retain complete reproducibility evidence. No mandatory storage metadata fields or specific archive mechanism are defined.

## Dataset semantics

- `price_adjustment`: nonempty string describing the price adjustment convention, including splits and dividends where applicable. Use `not_applicable` for data without prices and `unknown` when the convention is not established.
- `availability`: mapping with nonempty strings `timestamp` (what observation time means) and `known_at` (when the value is actually available, including publication lag/revision caveats). Use `unknown` for unverified semantics; `not_applicable` only if the concept genuinely does not apply. Time zone remains the existing top-level `timezone`.
- `schema`: mapping containing exactly one of `fields` (nonempty mapping of field names to nonempty type/description strings) or `path` (relative .yaml file inside the dataset directory, with a top-level nonempty `fields` mapping of the same shape). For genuinely unstructured data, use the literal string `not_applicable`. Do not use that value for an unknown structured schema.
- These describe the canonical dataset definition. If sources differ materially, use separate datasets or document source-specific semantics explicitly; do not silently mix incompatible values. The metadata is not proof of point-in-time availability. Unknown or unverified semantics require resolution before a formal study relying on them.

Illustrative example (not actual vendor verification):

```yaml
price_adjustment: "Unadjusted OHLC; corporate actions not applied."
availability:
  timestamp: "Exchange session date"
  known_at: "After session close; publication lag unverified"
schema:
  fields:
    date: date
    ticker: string
    open: float
    high: float
    low: float
    close: float
    volume: integer
```

## Validation

Run `uv run --locked python tools/check_repo.py` at root (or pass `--root PATH`). The checker reads metadata using safe YAML, rejects duplicate keys, validates asset shapes, Python syntax, links and local reference targets. Static audit checks structure, pinned historical references and recognizable import dependencies. With an explicit Git base, Change Audit also checks protected historical records. Neither proves execution, private/public status of URLs, licensing, dynamic dependency behavior, actual remote file hashes or absence of bias. Review those separately. CI also runs root pytest and Ruff. Independent Framework tests/lockfiles must be checked in their own environments when affected.

## Lifecycle

Use the applicable repo-local skills in .agents/skills/ (four asset maintenance Skills, audit-repo, manage-implementation-plan, manage-spec and run-experiment). Follow AGENTS.md for routing; the two new Skills do not expand task authorization. Add, update or delete only the requested assets. Submit formal changes through a branch and PR in accordance with AGENTS.md; do not merge automatically. Read-only audits require no PR; requested fixes do. Inspect active and historical references before a deletion; resolve live dependencies, preserve formal snapshots/results and report external note changes. Do not cascade-delete, rewrite history or delete remote data. If uncertain whether an asset is still needed, stop and report the blocker.


## IP-05A static audit

- Root allowlist: AGENTS.md, README.md, pyproject.toml, uv.lock, .python-version, .gitignore, optional .env.example, .agents/, .github/, frameworks/, datasets/, libs/, scripts/, docs/, tests/, tools/, outputs/, and optional specs/ and features/ directories (IP-07B). Optional roots must be directories when present in the candidate tree; neither is required for an otherwise valid standalone tree. Add a new root entry only with a contract update. In Git, inspect tracked/index paths and their working-tree contents; stage new files before checking them. A standalone explicit --root tree is also supported, excluding local ignored directories. Missing required files, unsafe symlinks and unsupported tracked files are errors.
- Frameworks require a src/ Python package with __init__.py, a Python test file, valid project TOML with project.name and lock TOML with integer version. This is structural validation, not proof of installation, a valid generated lock or successful tests.
- Coverage endpoints must both be ISO dates or both timezone-aware ISO timestamps, ordered start <= end. Timestamp comparisons use actual instants; mixed granularity and naive timestamps are rejected.
- PEP 723 scripts must have valid inline TOML metadata and their corresponding .py.lock (generated by uv); ordinary root-environment scripts must not have sidecar locks. Orphan locks and invalid metadata are errors. Parsing does not establish that dependencies resolve.
- Security scan blocks prohibited sensitive filenames and recognizable credential patterns. .env.example is allowed only without secrets. Possible private cloud/note links are separate REVIEW findings; inspect access manually. Pattern scanning is incomplete, and CI cannot prevent an already pushed secret from exposure. Review new files before staging/pushing; revoke or rotate exposed credentials. No credential values are printed.


## IP-05B historical integrity audit

- Formal result indexes: one Git-tracked YAML file directly under outputs/index/ per execution, with nonempty asset, git_commit, execution_id, command and sha256; datasets is a list of {id, snapshot}, possibly empty. Execution IDs are unique; SHA-256 uses 64 hex digits. Use full Git commit SHAs and safe relative asset paths. Asset and Snapshot references must resolve in the pinned commit, not merely in the current checkout. Referenced commits must be reachable from candidate HEAD so they remain in its history after merge. Missing or unreachable history blocks verification; no silent fallback to main.
- Snapshot IDs use letters, digits, underscores, dots and hyphens, starting with a letter or digit. The filename stem must match the ID. Optional members is a nonempty list of {path, sha256} with unique safe relative paths. By default the existing top-level sha256 describes exact preserved file/archive bytes. For a collection without one official byte stream, optionally set hash_scope: manifest; sha256 then hashes the UTF-8 JSON array of {path, sha256} member mappings sorted by path, lowercased hashes, sorted keys, no whitespace (separators comma and colon), no trailing newline, ensure_ascii=False. The checker verifies this digest against declared members; actual member bytes still require verification. No archive format or storage mechanism is mandated.
- Derived Snapshot lineage is a mapping with git_commit (full code commit), upstream (nonempty list of {id, snapshot}, optionally git_commit for a different pinned input commit), parameters (mapping, may be empty), and transformation (nonempty explanation). Upstream references default to the lineage code commit. Missing commits/metadata, self references and duplicate inputs are errors. Check actual code, source bytes and transformation evidence manually.
- Change Audit compares the selected candidate tree with an exact Git base via --base. It rejects changes to Snapshot identity, source, acquisition time, coverage, hash, hash_scope, members or lineage; new content requires a new Snapshot. Formal result YAML files are byte-immutable. Corrections require a new result index with a new execution ID. Validation status updates require new nonempty validation_evidence; other non-protected metadata corrections require new nonempty change_reason. Evidence and reasons are reviewed by a human, not accepted as proof of actual data verification.
- Removal of a Snapshot is blocked by default, even when apparently unused. References in either base or candidate formal result indexes or lineage block removal regardless of exception. An explicitly authorized reviewer may run Change Audit with --allow-snapshot-removal <exact-path> and --removal-reason <reason> after verifying historical references, retained evidence and approval. This is a scoped manual check; normal CI never supplies the exception. Do not remove an approved exception's historical Git objects or actual research evidence. If an exceptional deletion is needed, obtain explicit authorization and review a scoped CI change; never bypass CI or rewrite history. No automatic external data deletion.
- CI checks the actual PR merge checkout against the PR base SHA, and main pushes against the event before SHA. Fetch full history. Missing/zero/unavailable base fails closed. Running the checker without --base explicitly reports Change Audit NOT RUN. Static and Change Audit do not verify external bytes, actual acquisition time, or research bias.

Illustrative lineage (placeholders):

~~~yaml
members:
  - path: part.csv
    sha256: "<64 hex digits>"
lineage:
  git_commit: "<full commit>"
  upstream:
    - id: "<dataset-id>"
      snapshot: "<snapshot-id>"
  parameters: {}
  transformation: "<description>"
~~~

## IP-05C static dependency audit

The checker uses Python AST and registered repository module paths (including Framework src package names) to recognize ordinary absolute and relative imports. Frameworks and Scripts may use Libs; Lib-to-Lib edges must be acyclic. Lib-to-Framework/Script imports and direct cross-Framework imports are violations. Cycles report an asset chain and a source location. Internal imports within one asset are not cross-asset cycles. Unresolved external names are not treated as repository assets; ambiguous internal names are flagged for review. Dynamic imports, plugins, subprocesses, runtime path modifications and environment-dependent module resolution still require manual assessment. This is not a dependency solver.
