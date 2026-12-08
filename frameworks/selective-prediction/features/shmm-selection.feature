Feature: sHMM state-based rejection

  @SP-012
  Scenario: Naive rejection stays within the configured training bound
    Given training state visit rates and risks
    When Naive-sHMM selects states under a rejection bound
    Then it rejects the highest-risk prefix within that bound

  @SP-013
  Scenario: RLI separates its expected bound from realized decisions
    Given a fixed training state distribution and random seed
    When RLI-sHMM rejects the next highest-risk state
    Then its expected rejection equals the bound and its realized decisions repeat

  @SP-016
  Scenario: Ambiguity rejection uses a training-derived threshold
    Given positive and negative training sequences
    When the ambiguity baseline scores later sequences
    Then it applies the threshold fitted from training confidence only

  @SP-016 @SP-018
  Scenario: Ambiguity abstains when a training class is unavailable
    Given a rising price sample with no negative training label
    When the ambiguity baseline evaluates later sessions
    Then every prediction abstains with a training-only reason
