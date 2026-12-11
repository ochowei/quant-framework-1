# Glossary

This is a non-normative index of repository and Selective Prediction terms. The linked Specs define the authoritative requirements. `Effective` means a current Spec defines the term; it does not claim that every implementation is complete or accepted. `Planned` identifies design vocabulary only and does not establish a current contract.

## Repository assets and specifications

| Term | Description | Scope | Authority / Reference | Status | Aliases / Code Identifiers |
|---|---|---|---|---|---|
| Repository Asset | A registered Framework, Dataset, Lib or Script. Experiment Definition, Experiment Run and Result are lifecycle concepts, not additional asset types. | Repository | [Architecture, ARCH-002](../specs/architecture.md#arch-002-core-asset-types); [Asset](../specs/repository/asset.md) | Effective | Framework; Dataset; Lib; Script |
| Framework | An independently managed research package with its own implementation and environment. | Repository | [Asset, ASSET-001–007](../specs/repository/asset.md) | Effective | `frameworks/` |
| Dataset | A registered definition of data source, provenance and semantics, separate from any acquired Snapshot bytes. | Repository | [Asset, ASSET-008–013](../specs/repository/asset.md); [Dataset](../specs/repository/dataset.md) | Effective | `datasets/`; `dataset.yaml` |
| Snapshot | An immutable captured Dataset content version with manifest, member identity and byte-integrity evidence. | Repository data | [Snapshot, SNAP-002, SNAP-007–014](../specs/repository/snapshot.md) | Effective | Snapshot manifest and member identifiers |
| Lib | A reusable Python module or package shared by assets. | Repository | [Architecture, ARCH-004](../specs/architecture.md#arch-004-lib-responsibility); [Asset, ASSET-014–015](../specs/repository/asset.md) | Effective | `libs/` |
| Script | A directly runnable, single Python file for a standalone executable research task. | Repository | [Architecture, ARCH-006](../specs/architecture.md#arch-006-script-responsibility); [Asset, ASSET-016–018](../specs/repository/asset.md) | Effective | `scripts/` |
| Specification (Spec) | A normative document that defines requirements and acceptance for a contract; an implementation plan is not a Spec. | Repository governance | [Specification Standard, SPEC-003, SPEC-007, SPEC-027](../specs/specification-standard.md) | Effective | Spec |
| Requirement | A stable, uniquely identified normative obligation with applicable acceptance and verification evidence. | Specification | [Specification Standard, SPEC-003, SPEC-008–010](../specs/specification-standard.md) | Effective | Requirement ID |

## Experiment lifecycle

| Term | Description | Scope | Authority / Reference | Status | Aliases / Code Identifiers |
|---|---|---|---|---|---|
| Experiment Definition | The fixed selection of actual assets and execution conditions for intended research, independent of any run. | Research lifecycle | [Architecture, ARCH-012](../specs/architecture.md#arch-012-experiment-definition); [Experiment, EXP-011](../specs/repository/experiment.md) | Effective | — |
| Experiment Run | One uniquely identified, actual execution of an Experiment Definition. | Research lifecycle | [Architecture, ARCH-013](../specs/architecture.md#arch-013-run-identity); [Experiment, EXP-012](../specs/repository/experiment.md) | Effective | Run |
| Result | An output belonging to its actual Run; a new formal Result does not overwrite an earlier one. | Research lifecycle | [Architecture, ARCH-014](../specs/architecture.md#arch-014-result-integrity); [Result, RESULT-002, RESULT-007](../specs/repository/result.md) | Effective | — |

## Selective Prediction Framework

| Term | Description | Scope | Authority / Reference | Status | Aliases / Code Identifiers |
|---|---|---|---|---|---|
| MarketData | Verified, ordered observations for one instrument with source identity and optional actual observation, availability and tradability times. Unknown times remain unknown; a session date does not establish availability. | I01 / Framework input | [Selective Prediction, SP-027](../frameworks/selective-prediction/specs/selective-prediction.md#sp-027-marketdata-contract) | Effective | `MarketData` |
| Prediction Method | A method whose native workflow produces shared decision-facing predictions; its internal capabilities need not be separate interchangeable classes. It is distinct from Strategy. | I02–I06 | [Selective Prediction, SP-026, SP-035](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `SelectivePredictionMethod` |
| PredictionBatch | The shared decision-only prediction and selection output. Realized Outcomes are stored separately and cannot be decision inputs. | I06 | [Selective Prediction, SP-028–030](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `PredictionBatch` |
| Outcome | A realized target observation, return or label linked to a prediction with maturity and availability evidence; it is separate from decision data. | I07 / evaluation | [Selective Prediction, SP-030–031](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `Outcome`; `OutcomeBatch` |
| Strategy | An I08 decision process using MarketData and optional decision-only signals. It does not receive Outcomes or depend on a concrete predictor, and can operate without predictions. | I08 | [Selective Prediction, SP-032](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | Investment Strategy (descriptive alias); `Strategy` |
| StrategyResult | A Strategy's per-instrument decision, execution and valuation output, evaluated separately from the decision process. | I08 / I09 | [Selective Prediction, SP-032](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `StrategyResult`; `StrategyResultBatch` |
| Metrics | Evaluation summaries derived from eligible mature outcomes or Strategy results, with explicit denominators and null for undefined values. | I07 / I09 | [Selective Prediction, SP-031, SP-042–043](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `Metrics` |
| Always-Up | A deterministic baseline Prediction Method that emits the fixed Up prediction; it is not an investment Strategy. | I06 / baseline | [Selective Prediction, SP-038](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `method_id=always_up`; `variant_id=baseline` |
| Buy and Hold | An investment Strategy that holds an instrument and can operate without prediction signals. The existing monthly and daily strategies remain distinct. | I08 / baseline | [Selective Prediction, SP-040, SP-044](../frameworks/selective-prediction/specs/selective-prediction.md) | Effective | `buy_and_hold` (monthly); `buy_and_hold_daily` (daily) |
| Portfolio Strategy | A planned multi-instrument form of Strategy that manages shared capital, per-instrument positions and portfolio risk. It is not a new Repository asset type. | Planned multi-asset I08 | SP-IP04 V0.8 implementation plan (external, non-normative design source; public contract OPEN) | Planned | — |
| Signal Compatibility | Planned conditions for whether a Strategy can use a signal, including its type, horizon, unit, selection state and time availability. | Planned I08 | SP-IP04 V0.8 implementation plan (external, non-normative design source; public contract OPEN) | Planned | — |
| Allocation Policy | Planned Strategy-internal logic for producing target positions; it is not a new asset type or necessarily an independent Protocol. | Planned I08 | SP-IP04 V0.8 implementation plan (external, non-normative design source; public contract OPEN) | Planned | — |
| Signal Availability Time | Planned provenance for when a decision signal actually became usable. Exact public fields and handling of unknown availability remain open for approval; decision time alone does not prove availability. | Planned I06 / I08 | SP-IP04 V0.8 implementation plan (external, non-normative design source; public contract OPEN); current timing authority: [SP-027](../frameworks/selective-prediction/specs/selective-prediction.md#sp-027-marketdata-contract) | Planned | Field name not approved |

## Maintenance

- Keep entries concise and link to the current authoritative Spec. Update affected entries in the same change as approved changes to terminology or contracts.
- Use `Planned` only for design vocabulary whose normative contract is not yet effective. A plan can be cited as a design source, never as the authority for an Effective definition.
- Add aliases and code identifiers only when they exist in the current repository. Preserve historical identifiers and pinned execution records.
