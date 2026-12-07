# IP-07E1 specification audit evidence (non-normative)

Scope: the static Markdown specification structure, canonical Requirement identity and immediate-base identity history slice of IP-07E. The effective legacy contracts remain unchanged; this is not final acceptance.

## Actual TDD evidence

- D merge baseline: d6f45d3be6eaa53990639991ae0d044251483ad0; 89 tests.
- Test-first commit 24172139a153383a5cfbd730dca0933f8e75970f, [Red CI](https://github.com/ochowei/quant-framework-1/actions/runs/47787657303), job 146521785560. Command: `uv run --locked pytest --strict-markers --verify-pilot-scenarios`. Ten expected assertion failures, 91 passed, three existing BDD scenarios passed. The missing checks were required section/category, invalid identifier, missing criterion, unknown criterion reference, invalid method, retired criterion, missing retirement reason and historical deletion. The legal retired definition and identity move cases passed. The existing D fixture bodies were expanded to conform to the Spec structure without weakening the original duplicate/reference assertions.
- Implementation commit 0a908149f813dcf51e72bccdb9390c4245fd396b, [Green behavior CI](https://github.com/ochowei/quant-framework-1/actions/runs/47787913746), job 146522645774. Static/Change Audit, 101 tests (three BDD scenarios), lint passed; formatter found changes in two files. Apply only the observed formatting diff.

## Scope and limitations

Checks selected shared and asset-local Markdown files for canonical headings in Requirements, category, required sections, normative modal, duplicate IDs (including retired IDs), criterion syntax/method/known active ID, criterion presence for mandatory definitions, retirement reason and known/non-self replacements. The base comparison uses the existing exact reachable Git base check, and rejects removal or reactivation of a previously retired ID; moving a definition with its ID is permitted. This is a canonical-format parser, not a general Markdown linter or a semantic-equivalence checker. The exact-base comparison assumes preservation across prior accepted changes; it is not a search through all historical commits.

The presence of a criterion is not proof of a real verification mapping or a passing test. Gherkin/pytest reference validation, generalized scenario execution and generated traceability metrics, all eight Skills and PR/CI governance remain later IP-07E slices. No manual acceptance or data validity is inferred. No final cutover or historical artifact changes.
