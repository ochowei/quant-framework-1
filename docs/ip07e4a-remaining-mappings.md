# IP-07E4a remaining structural acceptance mappings (non-normative)

## Baseline

PR #20 merged at 40e73e348035552c0771f9887e3a99e686ef6488. [Main CI 47799561535](https://github.com/ochowei/quant-framework-1/actions/runs/47799561535) passed. Artifact 16050965628 was downloaded, ZIP SHA-256 ab46e059561dfc4f7d9f76b681c44d28f9bef56dfb3b24aaca77cb263b470277 checked locally and traceability.json parsed: report commit matches main, A=167, T=133, E=17, V=17. The 34 unmapped mandatory IDs match the first-batch inventory exactly.

## Actual characterization and mapping

The test-only initial commit a58d9da1537151603e43059ade7f0261fbcd40d9, [CI 47800133305](https://github.com/ochowei/quant-framework-1/actions/runs/47800133305) job 146563739505: 282 pytest tests passed (102 additional instances), Scenario 3/3, A=167 T=167 E=51 V=51, static/change audit and lint passed. Formatter failed on three test files; apply the observed diff. No new production behavior, invented Red, changed Spec, weakened assertion, authority, environment, CI configuration or history change. Final candidate CI must pass independently.

All tests below are in tests/test_asset_audit.py, tests/test_repository_layout.py or tests/test_traceability.py. The list is a historical review record; actual mapping is generated from collected pytest markers, not this table.

| Requirement | Mapped tests |
| --- | --- |
| ARCH-030 | test_root_layout_and_ignored_paths; test_optional_specification_roots; test_specification_root_must_be_directory; test_framework_scope_verifies_local_scenarios; test_colocated_lib_feature_collection |
| DATA-001 | test_adjustment_missing_or_invalid |
| DATA-002 | test_availability_missing_or_invalid |
| DEP-001 | test_default_python_and_project |
| DEP-003 | test_framework_toml_validation |
| DEP-006 | test_script_lock_pair; test_invalid_pep723_metadata_and_lock |
| DEP-007 | test_dependency_valid_and_reverse; test_dependency_cycles; test_cross_framework_and_external_import |
| RESULT-001 | test_reference_and_output_locations; test_local_output_directory_is_git_ignored |
| RESULT-003 | test_invalid_result_index_location; test_result_empty_datasets_and_duplicate_id |
| RESULT-004 | test_result_required_field; test_result_dataset_list; test_result_empty_datasets_and_duplicate_id |
| RESULT-005 | test_result_hash_and_safe_asset_path |
| RESULT-006 | test_result_pinned_reference_resolution; test_unreachable_historical_commit; test_result_history_and_rename |
| RESULT-007 | test_result_bytes_immutable; test_result_history_and_rename; test_result_correction_preserves_original |
| SNAP-002 | test_snapshot_identity |
| SNAP-003 | test_snapshot_required_fields; test_snapshot_aware_acquisition; test_snapshot_manifest_without_storage |
| SNAP-004 | test_snapshot_validation_vocabulary |
| SNAP-005 | test_coverage_order |
| SNAP-006 | test_snapshot_invalid_hash; test_snapshot_manifest_without_storage |
| SNAP-008 | test_snapshot_invalid_member_records; test_manifest_paths; test_members_and_lineage |
| SNAP-009 | test_canonical_member_manifest |
| SNAP-011 | test_lineage_required_fields; test_lineage_requires_mapping |
| SNAP-012 | test_lineage_rejects_unresolved_or_repeated_inputs; test_members_and_lineage |
| SNAP-015 | test_snapshot_change_and_evidence |
| SNAP-016 | test_snapshot_other_metadata_correction |
| SNAP-019 | test_snapshot_removal_exception |
| SNAP-020 | test_snapshot_removal_exception; test_members_and_lineage |
| SPEC-014 | test_optional_specification_roots; test_specification_root_must_be_directory; test_framework_scope_verifies_local_scenarios; test_colocated_lib_feature_collection |
| SPEC-015 | test_empty_repository_is_valid |
| VER-001 | test_empty_repository_is_valid; test_root_layout_and_ignored_paths; test_optional_specification_roots; test_specification_root_must_be_directory; test_required_root_file_missing |
| VER-002 | test_root_layout_and_ignored_paths; test_git_index_paths_and_untracked_files; test_standalone_candidate_ignores_local_caches |
| VER-003 | test_root_layout_and_ignored_paths; test_symlink_ancestor_is_rejected; test_required_root_file_missing; test_tracked_file_missing |
| VER-004 | test_empty_repository_is_valid; test_bad_script_and_duplicate_yaml; test_dangling_external_reference; test_checker_actual_exit_and_base_status |
| VER-005 | test_change_missing_base; test_checker_actual_exit_and_base_status |
| VER-016 | test_security_errors_redacted_and_review_separate; test_private_key_header_redaction |

## Explicit verification limits

- A/T/E/V retain the existing algorithm. T includes non-test method declarations, which have no actual execution evidence imported. A 100% T count is structural, not semantic acceptance. V is the automated status and not an assertion that all obligations in the linked normative prose are proved.
- DATA-001/002 test missing, blank and invalid metadata values; sentinel applicability, publication timing and timezone meaning still need review. RESULT-004 tests shape and empty-list acceptance, not whether the real execution used no Dataset. SNAP-015/016 test correction evidence/reason presence and changed text; evidence truth and human authorization are separate.
- ARCH-030/SPEC-014 test root allowance and local Feature collection for Framework/Lib fixtures. They do not prove all possible real asset layouts. DEP-006 validates lock pairing and inline syntax; actual generation/rename pairing in real changes and dependency resolution require review. RESULT-001 tests ignored output paths, not all actual executions. VER-016 is a limited recognizable-pattern check, not comprehensive secret detection. Actual external evidence, semantic completeness, reviewed applicability, and cross-environment aggregation remain open.
- Do not enable a final acceptance gate or change authority until E4b evidence integration, E4c semantic/applicability review and G are complete. No artificial PASS for unexecuted verification; no requirement is excluded from the mandatory denominator.
