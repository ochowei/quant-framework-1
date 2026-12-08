Feature: Training label availability

  @SP-002
  Scenario: A later target close is unavailable at the checkpoint
    Given two forward targets on consecutive sessions
    When training is cut off at the first target session
    Then only the first label is available
