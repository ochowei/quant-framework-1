Feature: Reproducible causal VARD research

  @SP-069
  Scenario: A single monthly forecast stream preserves VARD selection and causality
    Given a monthly VARD forecast stream with downside and non-candidate forecasts
    When the four VARD ablations select from the stream
    Then all variants retain the same monthly forecasts and D is a subset of B and C
    And non-candidates remain distinct from rejected defense candidates

  @SP-070
  Scenario: Matched controls compare the selected months within each time block
    Given downside candidates and realized monthly outcomes in two time blocks
    When matched VARD effects are evaluated
    Then the analytical control matches the accepted count within each block
    And zero accepted observations have no defined error rate

  @SP-071
  Scenario: Independent executions retain separate evidence and canonical results
    Given two isolated VARD study executions with identical frozen inputs
    When each execution trains its own monthly models
    Then their canonical results match and their execution identifiers differ
    And duplicate or missing monthly batches are rejected
