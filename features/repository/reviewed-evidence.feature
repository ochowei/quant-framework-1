Feature: Apply reviewed verification evidence
  Evidence may contribute only when it matches the candidate and applicable criterion.

  @SPEC-021 @SPEC-023 @SPEC-024
  Scenario: Accept exact reviewed synthetic evidence
    Given a synthetic reviewed evidence bundle
    When the exact bundle is imported
    Then the fixture verification is complete

  @SPEC-021 @SPEC-023
  Scenario: Reject a changed evidence member
    Given a synthetic reviewed evidence bundle
    When an evidence member changes before import
    Then the invalid import contributes no verified coverage

  @SPEC-023 @SPEC-024
  Scenario: Keep a required failing test despite reviewed inapplicability
    Given a synthetic reviewed evidence bundle
    When a mixed requirement has reviewed inapplicability and a failing test
    Then the applicable requirement remains counted and verification fails
