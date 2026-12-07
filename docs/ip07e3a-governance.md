# IP-07E3a governance entry points (non-normative)

## Scope and decision

Split the remaining E3 work into governance entry points (E3a) and independent environment/operational verification (E3b). This keeps the change reviewable; E-AC01–05 remain unchanged. The legacy contracts stay effective until G. No branch protection or repository settings changed. The original plan Skill V1.3 is retained byte-for-byte. The previous five operating Skills retain their full existing substantive instructions, with new migration guidance added. AGENTS.md retains the original instructions with heading levels adjusted, and adds task routing above them.

## Actual evidence

- Test-first commit bcf57b001fea9cd96a33d9c8ae49f3e5cce52127, [Red CI](https://github.com/ochowei/quant-framework-1/actions/runs/47791169208), job 146533477365. Command: `uv run --locked pytest --strict-markers --verify-scenarios --traceability-report="$RUNNER_TEMP/traceability.json"`. Four expected assertion failures: missing or wrong-name manifest for either approved new Skill was not detected; 111 existing tests passed, Scenario 3/3. No environment or syntax failure.
- Implementation 30def1e362605067dd4cc47babdba3630dfeca08, [Green behavior CI](https://github.com/ochowei/quant-framework-1/actions/runs/47791597578), job 146534918044. 115 passed, Scenario 3/3; static/change audit, Ruff lint and artifact upload passed. Formatter flagged the test file; apply observed diff without weakening assertions.
- Readback at implementation commit: eight expected manifest names present; existing five operating bodies preserved; manage-implementation-plan content unchanged from E2 main. Structural validation only, not a demonstration that an agent successfully completed every Skill workflow.

## Review matrix

| Skill | Entry and verification procedure | Remaining actual operation evidence |
| --- | --- | --- |
| manage-framework | Framework lifecycle, own locked environment, public contracts, dependencies | Independent temporary Framework exercise and scoped agent workflow pending |
| manage-dataset | Definition/Snapshot lifecycle, source and actual bytes, historical impact | Actual data and permission evidence pending F/G |
| manage-lib | Reusable API, dependency direction, focused tests | Scoped operation exercise pending |
| manage-script | Executable task, invocation, fixed input/output | Scoped operation exercise pending F/G |
| audit-repo | Read-only checks, exact base, traceability, actual evidence | Demonstrate scoped audit and report without repository changes in E3b |
| manage-implementation-plan | Existing V1.3 authority, plan vs execution authorization | Original content verified unchanged; actual plan updates are recorded externally |
| manage-spec | Atomic requirements, stable IDs, acceptance, approval and conflicts | Actual authorized example and rejection case pending |
| run-experiment | Readiness, pre-execution, post-execution, preservation; independent Run | IP-06B formal execution and reproduction in F |

## Remaining gates

E3b must verify independent Framework environments, general governance operation and appropriate CI gate scope; F/G must verify actual experiment and data evidence and the remaining mandatory criterion mappings. Existing migration CI retains all checks and does not turn the incomplete traceability report into a false PASS. Eight Skill manifests and routing exist; their semantic quality and real operation are not established by a manifest test. The approved final cutover and all eight final gates remain pending.
