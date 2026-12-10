Feature: Resumable sHMM fold batches
  Fold batches preserve the original full-sample walk-forward sequence.

  @SP-036 @SP-037
  Scenario: Interrupted fold batches resume without changing predictions
    Given a fixed complete sHMM sample and method settings
    When contiguous walk-forward folds are run in batches and resumed
    Then the assembled predictions match the monolithic run and checkpoints verify
