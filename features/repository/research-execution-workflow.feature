Feature: Unified research execution workflow
  Manual research study execution enforces rights gating, dry-run isolation, safe
  input validation, output integrity verification, and faithful Actions summaries.

  @REW-002
  Scenario: Reject non-dry-run execution without both rights confirmations
    Given a workflow study request for "static_rebalancing" in mode "exploratory_union" without publish confirmation
    When the workflow request is validated
    Then validation fails with a rights confirmation error

  @REW-002
  Scenario: Dry run validates inputs without processing market data or creating outputs
    Given a workflow study request for "volatility_targeting" in mode "dry_run" with synthetic repository context
    When the workflow runner executes the request
    Then the run succeeds without creating an output directory or processing market data
    And the step summary marks the run as a dry run without performance metrics

  @REW-002
  Scenario: Reject out-of-repository calendar path and invalid study parameters
    Given a workflow study request for "gradual_sma" with an out-of-repository calendar path and unsupported parameter key
    When the workflow request is validated
    Then validation fails rejecting the unsafe calendar path or disallowed parameter

  @REW-004
  Scenario: Fail closed when required study outputs are missing or corrupted
    Given a completed synthetic study output directory for "volatility_targeting" with a mismatched metrics checksum
    When output integrity verification runs
    Then verification fails closed without writing a workflow manifest

  @REW-004
  Scenario: Write verified workflow manifest with provenance hashes for valid outputs
    Given a valid synthetic study output directory for "static_rebalancing"
    When output integrity verification and manifest generation run
    Then "workflow_manifest.json" is created exclusively with output SHA-256 digests and exploration classification
    And existing study output files remain byte-unchanged

  @REW-007
  Scenario: Reject a formal job without both rights confirmations
    Given a workflow study request for "two_stage_study" in mode "formal_research" without publish confirmation
    When the workflow request is validated
    Then validation fails with a rights confirmation error

  @REW-007
  Scenario: Reject formal mode for a study without an approved formal contract
    Given an authorized workflow study request for "static_rebalancing" in mode "formal_research"
    When the workflow request is validated
    Then validation fails because no formal contract is registered for the study

  @REW-004 @REW-005 @REW-006 @REW-007 @SP-074
  Scenario: Preserve truthful provenance for an opted-in direct formal execution
    Given a valid synthetic formal output directory for the Two-Stage study
    And the execution channel is the Study-approved direct REW runner
    When output integrity verification, direct-runner summary rendering, and manifest generation run
    Then the manifest records direct_rew_runner and pending Result registration
    And the manifest has no GitHub run identifiers and no Actions Artifact metadata
    And the manifest identifies the repository-relative output directory
    And the summary is emitted to standard output with no Actions Artifact retention claim
    And canonical study outputs remain byte-unchanged

  @REW-007
  Scenario: Classify a fixed Two-Stage formal job in its manifest
    Given a valid synthetic formal output directory for the Two-Stage study
    When output integrity verification and manifest generation run
    Then "workflow_manifest.json" records formal classification, fixed matrix inputs, and pending Result registration
    And existing study output files remain byte-unchanged

  @REW-007
  Scenario: Classify an exploration request with the common mode
    Given a valid synthetic exploration output directory for the Two-Stage study using mode "exploration"
    When output integrity verification and manifest generation run
    Then "workflow_manifest.json" records exploration classification and no formal Result registration
    And existing study output files remain byte-unchanged

  @REW-007
  Scenario: Expose common execution modes at every manual research entrypoint
    Given the repository's registered manual research entrypoints
    When their workflow mode choices are inspected
    Then every entrypoint offers dry_run and exploration with dry_run as default
    And only the contracted Two-Stage entrypoint offers formal_research

  @REW-005
  Scenario: Render GitHub Actions summary strictly from study output metrics and diagnostics
    Given a valid synthetic study output directory for "gradual_sma" with metrics, comparisons, and pairing diagnostics
    When the GitHub Actions summary is rendered
    Then the summary contains the exact recorded period metrics, comparisons, diagnostics, and exploration limitations without recalculation
