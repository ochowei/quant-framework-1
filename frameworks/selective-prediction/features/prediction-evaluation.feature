Feature: Shared prediction evaluation
  Evaluation joins only matured outcomes and retains method-specific denominators.

  Scenario: Immature outcomes do not affect prediction metrics
    Given a decision batch and one mature plus one immature outcome
    When the shared prediction evaluator computes metrics
    Then only the mature outcome enters rates and the immature count is reported

  Scenario: An all-rejected cohort has undefined selective metrics
    Given a mature cohort with no accepted predictions
    When the shared prediction evaluator computes metrics
    Then coverage is zero and selective risk is null
