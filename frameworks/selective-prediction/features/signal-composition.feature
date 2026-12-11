Feature: Common method-strategy composition and signal compatibility
  Strategies consume decision-only PredictionBatch outputs through explicit compatibility checks without depending on concrete predictors.

  @SP-045
  Scenario: Compose compatible prediction methods with a single strategy
    Given verified daily market data and compatible predictions from distinct methods
    When the signals are composed with a single signal-following strategy
    Then each method produces valid strategy decisions without modifying the strategy

  @SP-045
  Scenario: Reject incompatible or unavailable prediction signals explicitly
    Given verified daily market data and a PredictionBatch with an incompatible type or future available_at
    When the signals are validated for strategy composition
    Then contract validation fails explicitly without substituting a silent sell

  @SP-045
  Scenario: Execute a compatible strategy without prediction signals
    Given verified daily market data and no prediction batch
    When a no-signal-capable strategy runs through the composition entry point
    Then it emits valid strategy decisions without requiring predictions
