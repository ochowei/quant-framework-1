Feature: Causal daily sHMM predictions

  @SP-017
  Scenario: Each prediction records its information boundary
    Given daily prices with a training and test window
    When the sHMM emits out-of-sample predictions
    Then every row records information, feature, target and training cutoffs

  @SP-017
  Scenario: Later prices do not alter earlier deployable decisions
    Given daily prices and a completed prediction prefix
    When prices after that prefix are perturbed
    Then earlier predictions and state decisions remain unchanged

  @SP-018
  Scenario: Evaluation reconciles abstentions with realized metrics
    Given sHMM predictions with accepted and rejected rows
    When realized outcomes are evaluated
    Then coverage, hit rate and selective risk match the accepted rows
