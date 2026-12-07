@SNAP-014
Feature: Snapshot immutability
  A registered Snapshot's identity and content are preserved.

  @ARCH-003
  Rule: Changed content receives a new Snapshot identity

    Scenario: Reject an overwrite of the registered content hash
      Given a registered Snapshot
      When its registered content hash is changed
      Then the change audit rejects the protected change

    Scenario: Register changed content under a new Snapshot ID
      Given a registered Snapshot
      When changed content is registered under a new Snapshot ID
      Then the change audit accepts the new Snapshot
      And the original manifest remains unchanged

    @DATA-009
    Scenario: Reject a change to the original Dataset version
      Given a registered Snapshot
      When its original Dataset version is changed
      Then the change audit rejects the protected change
