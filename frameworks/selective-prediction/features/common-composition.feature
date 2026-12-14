Feature: Common strategy composition and signal compatibility
  Strategies consume compatible decision-only predictions without depending on concrete models.

  @SP-046
  Scenario: Compatible prediction methods can be swapped for one strategy
    Given verified daily market observations and two compatible prediction methods
    When both methods run with the same signal-driven strategy through the common composition entrypoint
    Then both runs emit valid strategy decisions without modifying the strategy

  @SP-046
  Scenario: Incompatible prediction signals are rejected and no-signal strategies run directly
    Given verified daily market observations and an incompatible expected-return prediction batch
    When the signal-driven strategy validates the incompatible batch through the common composition entrypoint
    Then contract validation rejects the incompatible signal
    And a no-signal strategy still executes directly without a prediction method

  @SP-046 @SP-047
  Scenario: Later price changes do not alter earlier composed decisions
    Given verified daily market observations with a fixed decision cutoff
    When prices after the cutoff are perturbed and the common composition entrypoint is rerun
    Then earlier composed strategy decisions remain identical
