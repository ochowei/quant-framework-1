"""Prediction metrics, independent of any allocation rule."""

import pandas as pd

from .contracts import (
    ContractValidationError,
    Metric,
    Metrics,
    OutcomeBatch,
    PredictionBatch,
    SelectionStatus,
    validate_outcome_links,
)


def metrics(correct, accepted, true_positive):
    count = len(correct)
    selected = int(accepted.sum())
    return {
        "evaluated": count,
        "accepted": selected,
        "rejected": count - selected,
        "coverage": selected / count if count else None,
        "accuracy": float(correct.mean()) if count else None,
        "precision": float(correct[true_positive].mean())
        if true_positive.any()
        else None,
        "selective_risk": 1 - float(correct[accepted].mean()) if selected else None,
    }


def risk_coverage(correct, scores):
    ranked = correct.loc[scores.sort_values(ascending=False, kind="stable").index]
    count = len(ranked)
    errors = (~ranked).cumsum()
    return [
        {"accepted": k, "coverage": k / count, "risk": float(errors.iloc[k - 1] / k)}
        for k in sorted(
            {max(1, int(count * fraction)) for fraction in (0.1, 0.2, 0.3, 0.5, 1)}
        )
        if count
    ]


class SharedPredictionEvaluator:
    """Evaluate shared decisions against separately supplied matured outcomes."""

    def evaluate(self, predictions: PredictionBatch, outcomes: OutcomeBatch) -> Metrics:
        validate_outcome_links(predictions, outcomes)
        outcome_by_id = {item.prediction_id: item for item in outcomes.outcomes}
        selection_by_id = {item.prediction_id: item for item in predictions.selections}
        groups = {}
        for prediction in predictions.predictions:
            groups.setdefault((prediction.method_id, prediction.variant_id), []).append(
                prediction
            )

        if not groups:
            return Metrics(
                (
                    Metric(
                        name="accuracy",
                        value=None,
                        numerator=0,
                        denominator=0,
                        denominator_definition="evaluable predictions with mature outcomes",
                        cohort_id="empty",
                    ),
                    Metric(
                        name="coverage",
                        value=None,
                        numerator=0,
                        denominator=0,
                        denominator_definition="accepted predictions / predictions with mature outcomes",
                        cohort_id="empty",
                    ),
                    Metric(
                        name="selective_risk",
                        value=None,
                        numerator=0,
                        denominator=0,
                        denominator_definition="incorrect accepted predictions / accepted predictions",
                        cohort_id="empty",
                    ),
                    Metric(
                        name="ineligible_outcomes",
                        value=0.0,
                        cohort_id="empty",
                    ),
                )
            )

        result: list[Metric] = []
        for (method_id, variant_id), members in groups.items():
            matched = [
                (prediction, outcome_by_id[prediction.prediction_id])
                for prediction in members
                if prediction.prediction_id in outcome_by_id
            ]
            mature = [
                (prediction, outcome)
                for prediction, outcome in matched
                if outcome.label_matured_at is not None
                and outcome.target_observed_end is not None
                and (
                    outcome.realized_return is not None
                    if prediction.method_id == "vard"
                    else outcome.realized_direction is not None
                )
            ]
            evaluated = []
            for prediction, outcome in mature:
                correct = self._correct(prediction, outcome)
                if correct is not None:
                    evaluated.append((prediction, outcome, correct))
            mature_count = len(mature)
            status = {
                prediction.prediction_id: selection_by_id[
                    prediction.prediction_id
                ].status
                for prediction, _ in mature
            }
            accepted = [
                (prediction, outcome, correct)
                for prediction, outcome, correct in evaluated
                if status[prediction.prediction_id] is SelectionStatus.ACCEPTED
            ]
            coverage_count = sum(
                status[prediction.prediction_id] is SelectionStatus.ACCEPTED
                for prediction, _ in mature
            )
            start = min(
                (outcome.target_observed_start for _, outcome in mature),
                default=None,
            )
            end = max(
                (outcome.target_observed_end for _, outcome in mature),
                default=None,
            )
            window = f"{start}/{end}" if start is not None and end is not None else None

            def add(
                name: str,
                value: float | None,
                numerator: float | None = None,
                denominator: float | None = None,
                definition: str | None = None,
                *,
                cohort: str = "mature",
                _method_id: str = method_id,
                _variant_id: str = variant_id,
                _window: str | None = window,
            ) -> None:
                result.append(
                    Metric(
                        name=name,
                        value=value,
                        numerator=numerator,
                        denominator=denominator,
                        denominator_definition=definition,
                        method_id=_method_id,
                        variant_id=_variant_id,
                        cohort_id=cohort,
                        window_id=_window,
                    )
                )

            add(
                "ineligible_outcomes",
                float(len(members) - len(mature)),
                cohort="ineligible",
            )
            if method_id == "chronos_two_stage":
                self._two_stage_metrics(add, mature, selection_by_id, status)
            else:
                accuracy_rows = evaluated
                accuracy_count = sum(correct for _, _, correct in accuracy_rows)
                add(
                    "accuracy",
                    accuracy_count / len(accuracy_rows) if accuracy_rows else None,
                    accuracy_count,
                    len(accuracy_rows),
                    "mature, evaluable prediction/outcome pairs",
                )
                accepted_correct = sum(correct for _, _, correct in accepted)
                add(
                    "coverage",
                    coverage_count / mature_count if mature_count else None,
                    coverage_count,
                    mature_count,
                    "accepted predictions / predictions with mature outcomes",
                )
                add(
                    "selective_risk",
                    1 - accepted_correct / len(accepted) if accepted else None,
                    len(accepted) - accepted_correct,
                    len(accepted),
                    "incorrect accepted predictions / accepted predictions",
                )
                if method_id == "confidence":
                    positive = [
                        item for item in evaluated if item[0].prediction_value == 1
                    ]
                    true_positive = sum(correct for _, _, correct in positive)
                    add(
                        "precision",
                        true_positive / len(positive) if positive else None,
                        true_positive,
                        len(positive),
                        "correct up predictions / predicted-up predictions",
                    )
                    ranked = [
                        (prediction, correct)
                        for prediction, _, correct in evaluated
                        if prediction.reliability is not None
                        and prediction.reliability.value is not None
                    ]
                    if ranked:
                        scores = pd.Series(
                            [prediction.reliability.value for prediction, _ in ranked]
                        )
                        correctness = pd.Series(
                            [correct for _, correct in ranked], dtype=bool
                        )
                        for point in risk_coverage(correctness, scores):
                            errors = round(point["risk"] * point["accepted"])
                            add(
                                f"ex_post_risk_at_coverage_{point['coverage']:.2f}",
                                point["risk"],
                                errors,
                                point["accepted"],
                                "retrospective score-ranked errors / top-scored realized predictions",
                                cohort="ex_post_ranked",
                            )
                elif method_id == "vard":
                    candidates = [
                        prediction
                        for prediction, outcome in mature
                        if prediction.prediction_value is not None
                        and prediction.prediction_value < 0
                        and outcome.realized_return is not None
                    ]
                    defended = [
                        item
                        for item in candidates
                        if status[item.prediction_id] is SelectionStatus.ACCEPTED
                    ]
                    realized_down = sum(
                        outcome_by_id[item.prediction_id].realized_return < 0
                        for item in defended
                    )
                    add(
                        "defense_precision",
                        realized_down / len(defended) if defended else None,
                        realized_down,
                        len(defended),
                        "accepted defenses followed by a decline / accepted defenses",
                    )
                    add(
                        "candidate_retention",
                        len(defended) / len(candidates) if candidates else None,
                        len(defended),
                        len(candidates),
                        "accepted defenses / negative-expected-return candidates",
                    )
                elif method_id.startswith("shmm."):
                    expected = [
                        prediction.diagnostics.get("expected_rejection_probability")
                        for prediction, _ in mature
                        if prediction.diagnostics.get("expected_rejection_probability")
                        is not None
                    ]
                    add(
                        "expected_rejection_rate",
                        sum(expected) / len(expected) if expected else None,
                        sum(expected) if expected else None,
                        len(expected),
                        "mean per-decision expected rejection probability",
                    )
                    rejected = sum(
                        state is not SelectionStatus.ACCEPTED
                        for state in status.values()
                    )
                    add(
                        "actual_rejection_rate",
                        rejected / mature_count if mature_count else None,
                        rejected,
                        mature_count,
                        "rejected or abstained predictions / predictions with mature outcomes",
                    )
        return Metrics(tuple(result))

    @staticmethod
    def _correct(prediction, outcome) -> bool | None:
        value = prediction.prediction_value
        if value is None:
            return None
        if prediction.method_id in ("confidence", "always_up"):
            if outcome.realized_direction is None:
                return None
            return int(value) == int(outcome.realized_direction > 0)
        if prediction.method_id == "vard":
            if outcome.realized_return is None:
                return None
            return bool(float(value) < 0) == bool(outcome.realized_return < 0)
        if prediction.method_id.startswith("shmm."):
            if outcome.realized_direction is None:
                return None
            return int(value) == int(outcome.realized_direction > 0)
        if prediction.method_id == "chronos_two_stage":
            if outcome.realized_direction is None:
                return None
            return int(value) == int(outcome.realized_direction)
        raise ContractValidationError(
            f"no evaluation semantics registered for method_id {prediction.method_id!r}"
        )

    @staticmethod
    def _two_stage_metrics(add, mature, selection_by_id, status) -> None:
        primary_signals = [
            prediction
            for prediction, _ in mature
            if prediction.diagnostics.get("primary_direction") in (-1, 1)
        ]
        accepted = [
            prediction
            for prediction in primary_signals
            if selection_by_id[prediction.prediction_id].status
            is SelectionStatus.ACCEPTED
        ]
        add(
            "m1_coverage",
            len(primary_signals) / len(mature) if mature else None,
            len(primary_signals),
            len(mature),
            "M1 directional signals / valid Two-Stage predictions",
        )
        add(
            "m2_gate_coverage",
            len(accepted) / len(primary_signals) if primary_signals else None,
            len(accepted),
            len(primary_signals),
            "M2 accepted signals / eligible M1 directional signals",
        )
        correct = [
            prediction.prediction_value == outcome.realized_direction
            for prediction, outcome in mature
            if prediction.prediction_value is not None
            and outcome.realized_direction is not None
        ]
        add(
            "accuracy",
            sum(correct) / len(correct) if correct else None,
            sum(correct),
            len(correct),
            "correct directional calls / non-abstaining predictions with mature labels",
        )
        accepted_pairs = [
            (prediction, outcome)
            for prediction, outcome in mature
            if selection_by_id[prediction.prediction_id].status
            is SelectionStatus.ACCEPTED
        ]
        correct_accepted = sum(
            prediction.prediction_value == outcome.realized_direction
            for prediction, outcome in accepted_pairs
        )
        add(
            "selective_risk",
            1 - correct_accepted / len(accepted_pairs) if accepted_pairs else None,
            len(accepted_pairs) - correct_accepted,
            len(accepted_pairs),
            "incorrect accepted predictions / accepted predictions",
        )
