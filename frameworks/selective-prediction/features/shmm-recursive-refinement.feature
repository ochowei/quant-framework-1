Feature: Recursive refinement method identity

  @SP-014
  Scenario: Original refinement preserves constrained transition mass
    Given a trained HMM with one heavy state
    When that state is refined by TrainRefiningHMM
    Then external and internal transition masses follow the paper constraints

  @SP-015
  Scenario: The retained hierarchy approximation remains separately named
    Given the configured recursive refinement implementations
    When method identities are reported
    Then the approximation is never identified as RR Original
