---
name: manage-dataset
description: Create, update, rename or delete a Dataset definition or register a verified immutable Snapshot in datasets/; maintain source, provenance and Framework links.
---

# manage-dataset

## Specification-driven workflow

Inputs: requested definition/Snapshot operation, actual source, provenance, rights, semantic fields, affected assets and authorization. Read specs/specification-standard.md and specs/repository/{asset,dataset,snapshot,result,verification}.md. Use manage-spec for changed public data contracts. Establish actual acquisition and content integrity separately from point-in-time availability. Design applicable acceptance before new behavior; use Dataset-local Specs and shared Dataset Features/tests as appropriate. Output: definition or manifest, actual provenance/hash evidence, affected reference updates, PR and unresolved limitations. Stop on missing necessary data, unsafe storage, unclear rights or unapproved removal. Existing lifecycle instructions remain effective.

Read root AGENTS.md and the applicable Specs first; docs/asset-contract.md is their navigation index. Inspect the current tree, relevant references and Git status before edits. Work on a branch, preserve unrelated changes, and never merge without authorization. Do not invent references, data, results or lockfiles. Do not publish private links, credentials or restricted data. After changes run `uv run --locked python tools/check_repo.py`, `uv run --locked pytest`, `uv run --locked ruff check .` and `uv run --locked ruff format --check .`. Report actual results. Submit every formal repository change through a PR (open one or update the existing PR for the task); do not commit directly to main or merge automatically. Read-only work needs no PR. If unable to submit a PR, report the blocker.

## Add
- Create datasets/<id>/dataset.yaml with stable ID, version, description, frequency, timezone, format, sources, frameworks and references. Include required price_adjustment, availability (timestamp and known_at), and schema per specs/repository/dataset.md. Use explicit unknown/not_applicable only as specified; never equate a field description with verified point-in-time data. Use inline schema.fields or schema.path to a local YAML file.
- Distinguish data source from storage. Add snapshots/<snapshot-id>.yaml only for real acquired data. Record source_id, dataset_version, acquired_at, coverage, sha256, validation and member manifest for multi-file data. Use the optional members list and lineage mapping specified in specs/repository/snapshot.md for multi-file and derived data. Pin upstream Snapshot references to actual commits.
- Keep large/restricted data out of Git; maintain one official copy per snapshot and verified backups as needed. Do not require a storage provider, locator or storage ID field; keep private storage identifiers out of Git. Never silently substitute a source or data version. Register Framework links in both directions (Framework is authoritative).

## Update / rename
- Change the definition version for meaningful definition changes, including changes to price adjustment, availability or schema. Preserve historical definitions through pinned commits. Never overwrite a snapshot's bytes or identity; new content means a new snapshot. Relocation requires verified same hash and recorded migration.
- Apply ARCH-031/ASSET-025 to affected Dataset Specs, README, metadata, schema, ingestion and consumer assumptions (including price adjustment and availability); coordinate necessary caller/Framework changes within authorized scope. For ID changes, update active Framework links and references. Preserve historical snapshots and pinned research references.

## Delete
- Check Framework links, derived data lineage, scripts and formal output indexes. Block deletion of snapshots referenced by formal research; retain their manifests and official content. Prefer deprecating a dataset that still has historical dependencies.
- Remove only the requested unused definition or unreferenced snapshot after impact review and explicit authorization; remove active links on both sides. Do not delete external stored files automatically. Report unresolved external notes.

For history-sensitive changes run `uv run --locked python tools/check_repo.py --base <exact-base-commit>`. Do not edit protected Snapshot identity, content or lineage fields. Record new validation_evidence or change_reason for permitted metadata updates. A removal exception requires explicit authorization, verified historical impact and the scoped review procedure in the contract; never silently bypass CI.
