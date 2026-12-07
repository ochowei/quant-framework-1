# IP-07E4a acceptance mapping inventory (non-normative)

## Baseline and scope

Actual main commit 79a55c2ff5c30e6052ab8bc2b0f9ba457b0e3099 after PR #19. [Main CI 47797238816](https://github.com/ochowei/quant-framework-1/actions/runs/47797238816), traceability artifact 16050550794, ZIP SHA-256 `e6a2e33e697c93f9dad785f53e874766c2ba88f04aa20c503e9ea75a9aed573d`. The actual ZIP was downloaded, its SHA-256 checked and traceability.json parsed; report commit matches main. A=167, T=117, E=1, V=1; exactly 50 mandatory IDs have an unmapped criterion, all pytest. Non-test method declarations within T are not proof of execution. No applicability exclusions. The inventory below covers all 50 baseline gaps and is a review record, not a manually maintained authority or registry.

First bounded batch: 16 Asset/Dataset structural criteria. Tests are existing behavior characterization, not new checker behavior; no artificial Red. All original assertions are retained. New fixture tests exercise concrete positive and negative cases. No changed Specs, legacy contract, research bytes, indexes, checker, CI or lock. Actual initial [CI 47797941650](https://github.com/ochowei/quant-framework-1/actions/runs/47797941650), job 146556335706: 180 tests, 3/3 BDD, A=167 T=133 E=17 V=17; audit and lint passed, Ruff formatting failed; formatting corrected from its actual diff. Final candidate CI required.

## First batch mappings

All named tests are in tests/test_asset_audit.py. These are actual structural test references, not proof of every applicable semantic or manual obligation. No criterion wording weakened.

| Requirement | Test names |
| --- | --- |
| ASSET-001 | test_linked_assets_are_valid; test_framework_required_path |
| ASSET-002 | test_framework_structure |
| ASSET-003 | test_asset_identity_rejects_mismatch_or_invalid_directory |
| ASSET-004 | test_linked_assets_are_valid; test_framework_missing_metadata_field |
| ASSET-005 | test_framework_entrypoint; test_library_only_framework_can_omit_entrypoint |
| ASSET-008 | test_linked_assets_are_valid; test_dataset_registration_without_snapshot_or_data |
| ASSET-009 | test_dataset_semantics_required; test_dataset_missing_metadata_field |
| ASSET-010 | test_invalid_dataset_source_records |
| ASSET-011 | test_valid_relationship_pairs; test_malformed_relationships |
| ASSET-012 | test_linked_assets_are_valid; test_missing_reverse_link; test_missing_forward_link; test_valid_relationship_pairs; test_dangling_and_duplicate_relationships |
| ASSET-014 | test_lib_shape |
| ASSET-016 | test_script_shape |
| ASSET-020 | test_dangling_external_reference; test_reference_container_shape |
| ASSET-021 | test_reference_required_and_optional_fields |
| ASSET-022 | test_dangling_external_reference; test_invalid_reference_key |
| DATA-003 | test_dataset_availability_and_inline_schema; test_external_schema_and_unstructured_dataset; test_invalid_schema_path; test_invalid_external_schema; test_missing_or_ambiguous_schema |

## Remaining 34 baseline gaps

Candidate existing tests and specific gaps to review, not PASS or a promise that listed tests are sufficient. Add focused cases where missing, and treat manual/semantic portions separately. Do not assign a marker solely to improve the metric.

| Requirement | Scope | Existing candidate | Next check |
| --- | --- | --- | --- |
| ARCH-030 | Optional roots and local collection | test_optional_specification_roots; test_specification_root_must_be_directory; test_framework_scope_verifies_local_scenarios | Review all required root and asset-local collection cases. |
| DATA-001 | Adjustment metadata | test_dataset_semantics_required | Missing/empty cases and semantic sentinel review. |
| DATA-002 | Availability metadata | test_dataset_semantics_required; test_dataset_availability_and_inline_schema | Missing/empty each key and actual meanings/timezone review. |
| DEP-001 | Default Python/environment | test_default_python_and_project; main CI | Verify actual locked Python and configuration consistency. |
| DEP-003 | Framework TOML | test_framework_structure | Missing project.name and noninteger lock version. |
| DEP-006 | Script lock pairing | test_script_lock_pair; test_invalid_pep723_metadata_and_lock | Review exact criterion coverage and preserve rename pairing evidence. |
| DEP-007 | Static imports | test_dependency_valid_and_reverse; test_dependency_cycles; test_cross_framework_and_external_import | Review cycle chain/source-location evidence. |
| RESULT-001 | Local output layout | test_reference_and_output_locations; F actual commands | Verify output layout and ignore policy; distinguish actual execution. |
| RESULT-003 | Index location | test_result_empty_datasets_and_duplicate_id | Add invalid index location case. |
| RESULT-004 | Index fields | test_invalid_result_reference; test_result_empty_datasets_and_duplicate_id | Add missing/invalid field and non-list datasets cases; review empty-list semantics. |
| RESULT-005 | Index hash/path | test_invalid_result_reference | Confirm exact criterion mapping. |
| RESULT-006 | Pinned references | test_result_history_and_rename; test_invalid_result_reference; test_unreachable_historical_commit | Confirm missing/unreachable and legal historical cases. |
| RESULT-007 | Index immutability | test_result_history_and_rename; test_result_bytes_immutable | Add new correction ID with old bytes intact. |
| SNAP-002 | Manifest identity | test_snapshot_manifest_without_storage | Add mismatch and invalid filename ID. |
| SNAP-003 | Manifest fields | test_snapshot_integrity_fields_still_required; test_snapshot_manifest_without_storage | Add required field and invalid acquisition timestamp cases. |
| SNAP-004 | Manifest status vocabulary | test_snapshot_integrity_fields_still_required | Add invalid integrity and PIT statuses. |
| SNAP-005 | Coverage endpoints | test_coverage_order | Confirm exact criterion mapping. |
| SNAP-006 | Hash format | test_snapshot_manifest_without_storage; test_snapshot_integrity_fields_still_required | Confirm exact criterion mapping. |
| SNAP-008 | Member records | test_manifest_paths; test_members_and_lineage | Add malformed member hashes/shape. |
| SNAP-009 | Canonical digest | test_canonical_member_manifest | Confirm exact criterion mapping. |
| SNAP-011 | Derived lineage fields | test_members_and_lineage | Add malformed/missing fields and empty upstream. |
| SNAP-012 | Pinned lineage | test_members_and_lineage | Add self and duplicate references. |
| SNAP-015 | Validation correction | test_snapshot_change_and_evidence | Confirm missing/reused evidence and review status. |
| SNAP-016 | Other metadata correction | test_snapshot_change_and_evidence | Add separate reason cases, not validation evidence. |
| SNAP-019 | Default removal denial | test_snapshot_removal_exception | Confirm explicit default rejection. |
| SNAP-020 | Referenced removal denial | test_snapshot_removal_exception; test_members_and_lineage | Confirm formal and derived references. |
| SPEC-014 | Optional roots | test_optional_specification_roots; test_specification_root_must_be_directory | Review asset-local collection evidence separately. |
| SPEC-015 | Optional absence | test_empty_repository_is_valid | Confirm no optional roots required. |
| VER-001 | Root layout | test_root_layout_and_ignored_paths; test_optional_specification_roots; test_specification_root_must_be_directory | Confirm exact criterion mapping. |
| VER-002 | Candidate paths | test_git_index_paths_and_untracked_files; test_root_layout_and_ignored_paths | Confirm Git/standalone and ignored paths. |
| VER-003 | Unsafe paths | test_root_layout_and_ignored_paths; test_symlink_ancestor_is_rejected | Confirm missing paths and symlinks. |
| VER-004 | Static audit behavior | test_bad_script_and_duplicate_yaml; asset/history/dependency tests | Review complete checker contract and actual exit code. |
| VER-005 | Change Audit base | test_change_missing_base; main CI | Add/verify no-base status and exact-base command. |
| VER-016 | Sensitive data scan | test_security_errors_redacted_and_review_separate; test_private_key_header_redaction | Confirm exact criterion mapping and redaction. |

## Follow-up

- Complete the remaining structural mappings and focused regressions. A generated report must distinguish actual test collection and execution from declarations.
- Introduce traceable non-test evidence and reviewed applicability without accepting unsupported, stale, mismatched or self-approved evidence. The F evidence and independent Framework reports remain separate until correctly integrated.
- Review semantic sufficiency of existing and new mappings, including multi-clause criteria and the legacy contract migration. The report's V count is an automated criterion status, not human acceptance or repository-wide semantic proof.
- Retain all historical evidence. No final authority cutover, strict completeness claim, or E/G closure.
