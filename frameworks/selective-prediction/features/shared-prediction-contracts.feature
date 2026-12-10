Feature: Shared selective prediction contracts
  The shared records must preserve method semantics, source timing, and outcome isolation.

  @SP-027 @SP-033
  Scenario: A MarketData record retains verified identity and unknown source times
    Given a verified daily price series with an unknown source availability time
    When it is wrapped as MarketData
    Then its snapshot identity and unknown time remain unchanged

  @SP-028 @SP-029 @SP-030
  Scenario: A decision batch carries selection without realized outcomes
    Given a prediction and its accepted selection
    When a PredictionBatch is created
    Then it links the selection and contains no realized outcome fields

  @SP-029
  Scenario: A VARD forecast with no defense candidate is not an abstention
    Given a VARD expected-return prediction above zero
    When the method records that no defense is needed
    Then the selection is a not-a-candidate status with an explicit reason

  @SP-030
  Scenario: A realized Outcome retains unknown source availability
    Given a prediction with a unique identifier
    When its realized Outcome has a maturity time but unknown source availability
    Then the Outcome links to the prediction and leaves availability unknown

  @SP-030 @SP-033
  Scenario: An Outcome without maturity cannot carry realized values
    Given a prediction with a unique identifier
    When its realized Outcome omits the label maturity time
    Then contract validation rejects the Outcome

  @SP-028 @SP-033
  Scenario: A prediction information cutoff cannot follow its decision time
    Given a prediction whose information cutoff follows its decision time
    When the prediction is validated
    Then contract validation rejects the impossible time order

  @SP-031 @SP-033
  Scenario: Undefined metrics preserve null and denominator semantics
    Given a metric with an empty denominator
    When it is recorded in Metrics
    Then its value is null and its denominator definition is retained
