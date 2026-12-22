Feature: Preserve formal history
  A recorded result and its required Snapshot cannot be silently removed or changed.

  @RESULT-007
  Scenario: Reject editing a recorded result index
    Given a recorded formal result
    When the recorded index is edited
    Then the historical edit is rejected

  @RESULT-007
  Scenario: Reject removing a recorded result index
    Given a recorded formal result
    When the recorded index is removed
    Then the historical removal is rejected

  @RESULT-007
  Scenario: Register a correction with a new execution identity
    Given a recorded formal result
    When a correction uses a new execution ID
    Then the correction is accepted and the recorded index remains unchanged

  @SNAP-019
  Scenario: Reject removing an apparently unused Snapshot
    Given a registered Snapshot without a recorded result
    When removal is requested without authorization
    Then the unauthorized removal is rejected

  @SNAP-020
  Scenario: Reject removing a Snapshot used by a formal result
    Given a recorded formal result
    And a registered Snapshot referenced by a formal result
    When removal is requested with an exception
    Then the referenced removal is rejected

  @RESULT-009
  Scenario: Accept a compact Result record with its canonical hash
    Given a valid version 2 formal Result record with synthetic research conclusions
    When the formal Result index is audited
    Then the record passes its canonical saved-result hash check

  @RESULT-009
  Scenario: Reject a compact Result record with a mismatched hash
    Given a valid version 2 formal Result record with synthetic research conclusions
    When its canonical saved-result hash is changed
    Then the formal Result index fails validation

  @RESULT-010
  Scenario: Record verified outputs as discarded and unavailable
    Given a valid version 2 formal Result record with synthetic research conclusions
    When every source output is recorded as discarded after required gates
    Then the index identifies each source hash and marks it not retrievable

  @RESULT-010
  Scenario: Reject a discarded output marked retrievable
    Given a valid version 2 formal Result record with synthetic research conclusions
    When a discarded source output is marked retrievable
    Then the index rejects a discarded output marked retrievable
