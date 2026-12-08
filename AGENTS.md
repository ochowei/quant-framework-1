# Agent instructions

## Working entry point

This repository reproduces and extends executable quantitative research methods. It is not a research-report platform. Start with the requested scope and determine the working mode: development, maintenance, exploration, formal experiment, or reproduction. Read-only audit and plan maintenance are governance tasks, not authorization to implement or run a study.

### Authority

Read [architecture](specs/architecture.md), [specification standard](specs/specification-standard.md) and the relevant [domain specifications](specs/repository/). After the authorized IP-07G merge, these Specs are the normative authority. Use the [contract index](docs/asset-contract.md) to find the relevant domain and historical sources. AGENTS.md and Skills guide operation rather than establish a second contract. On conflict or possible loss of a legacy obligation, stop the affected change and seek resolution.

### Skill routing

| Task | Read and follow |
| --- | --- |
| Framework lifecycle | [manage-framework](.agents/skills/manage-framework/SKILL.md) |
| Dataset definition or Snapshot lifecycle | [manage-dataset](.agents/skills/manage-dataset/SKILL.md) |
| Reusable code | [manage-lib](.agents/skills/manage-lib/SKILL.md) |
| Single executable research task | [manage-script](.agents/skills/manage-script/SKILL.md) |
| Requirement or specification lifecycle | [manage-spec](.agents/skills/manage-spec/SKILL.md) |
| Exploration, formal execution or reproduction | [run-experiment](.agents/skills/run-experiment/SKILL.md) |
| Read-only compliance | [audit-repo](.agents/skills/audit-repo/SKILL.md) |
| Implementation plan maintenance | [manage-implementation-plan](.agents/skills/manage-implementation-plan/SKILL.md) |

Choose the primary skill for the requested outcome and read additional skills only when their responsibilities are needed. Do not treat routing as expanded authorization. Use the actual repository files as the operating guidance; do not rely on a remembered version. No central dispatcher is required.

### Development and completion

- Identify applicable requirements, acceptance conditions, affected assets and verification scope before editing. Use manage-spec for proposed contract changes; public contract changes require human approval.
- For new or corrected testable behavior, record genuine Red/Green evidence under VER-011 and ARCH-020. Existing behavior may be characterized without fabricated Red. Use applicable Gherkin and direct tests; follow the Specification Standard for references.
- Run the repository audit and applicable locked checks described by audit-repo. Run the actual locked checker before opening a formal PR (VER-019). CI checks complete applicable requirement mapping and reports actual verification coverage separately. Independent Framework environments remain separate. See VER-012–014 for PR records, actual results and CI scope.
- Apply GOV-011/012 when choosing deliverables and before submitting a PR or closing a plan. Record temporary-file disposition in the existing PR or external plan; do not create a separate repository report just to prove cleanup.
- Use the [PR template](.github/pull_request_template.md). Distinguish implementation, verification and human acceptance. Report BLOCKED, NOT_RUN or UNVERIFIED work rather than claiming completion. Never automatically merge. Do not change branch protection, visibility, approved scope or effective authority without authorization.

### Research and history safeguards

Consult the applicable Dataset, Snapshot, Experiment and Result Specs before research or asset changes. Use pinned inputs, actual verification and preserved results; distinguish exploration from formal execution. Review historical dependencies and follow applicable deletion protections. Follow the publication safeguards in the Governance Spec. The existing manage-implementation-plan Skill remains authoritative for plan documents; a plan is not execution authorization (GOV-008/009).
