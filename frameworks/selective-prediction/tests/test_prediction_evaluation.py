from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when


def _api():
    from selective_prediction.contracts import (
        Outcome,
        OutcomeBatch,
        Prediction,
        PredictionBatch,
        Selection,
    )

    first = Prediction(
        prediction_id="p1",
        instrument="XYZ",
        method_id="confidence",
        variant_id="historical",
        decision_time=date(2026, 1, 2),
        information_cutoff=date(2026, 1, 2),
        training_cutoff=date(2026, 1, 1),
        target_start=date(2026, 1, 2),
        target_end=date(2026, 1, 5),
        prediction_type="binary_direction",
        prediction_value=1,
        diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
    )
    second = Prediction(
        prediction_id="p2",
        instrument="XYZ",
        method_id="confidence",
        variant_id="historical",
        decision_time=date(2026, 1, 5),
        information_cutoff=date(2026, 1, 5),
        training_cutoff=date(2026, 1, 2),
        target_start=date(2026, 1, 5),
        target_end=date(2026, 1, 6),
        prediction_type="binary_direction",
        prediction_value=0,
        diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
    )
    batch = PredictionBatch(
        (first, second),
        (
            Selection("p1", "accepted", "threshold_met"),
            Selection("p2", "rejected", "below_threshold"),
        ),
    )
    mature = Outcome(
        prediction_id="p1",
        target_observed_start=date(2026, 1, 2),
        target_observed_end=date(2026, 1, 5),
        realized_return=0.02,
        realized_direction=1,
        realized_label=1,
        label_matured_at=date(2026, 1, 5),
        outcome_available_at=None,
    )
    immature = Outcome(
        prediction_id="p2",
        target_observed_start=date(2026, 1, 5),
        target_observed_end=None,
        realized_return=None,
        realized_direction=None,
        realized_label=None,
        label_matured_at=None,
        outcome_available_at=None,
    )
    return batch, OutcomeBatch((mature, immature))


@scenario(
    "../features/prediction-evaluation.feature",
    "Immature outcomes do not affect prediction metrics",
)
@pytest.mark.requirement("SP-030", "SP-031", "SP-033")
def test_evaluator_uses_only_mature_outcomes():
    pass


@given(
    "a decision batch and one mature plus one immature outcome",
    target_fixture="evaluation_inputs",
)
def evaluation_inputs():
    return _api()


@when(
    "the shared prediction evaluator computes metrics",
    target_fixture="evaluation_metrics",
)
def evaluate(evaluation_inputs):
    from selective_prediction.evaluation import SharedPredictionEvaluator

    batch, outcomes = evaluation_inputs
    return SharedPredictionEvaluator().evaluate(batch, outcomes)


@then("only the mature outcome enters rates and the immature count is reported")
def verify_evaluation_counts(evaluation_metrics):
    values = {item.name: item for item in evaluation_metrics.items}
    assert values["coverage"].numerator == 1
    assert values["coverage"].denominator == 1
    assert values["accuracy"].value == 1.0
    assert values["ineligible_outcomes"].value == 1


@scenario(
    "../features/prediction-evaluation.feature",
    "An all-rejected cohort has undefined selective metrics",
)
@pytest.mark.requirement("SP-031", "SP-033")
def test_evaluator_all_rejected_null_risk():
    pass


@given(
    "a mature cohort with no accepted predictions", target_fixture="evaluation_inputs"
)
def rejected_cohort():
    batch, outcomes = _api()
    from selective_prediction.contracts import PredictionBatch, Selection

    return PredictionBatch(
        batch.predictions,
        (
            Selection("p1", "rejected", "below_threshold"),
            Selection("p2", "rejected", "below_threshold"),
        ),
    ), outcomes


@then("coverage is zero and selective risk is null")
def verify_null_selective_risk(evaluation_metrics):
    values = {item.name: item for item in evaluation_metrics.items}
    assert values["coverage"].value == 0
    assert values["selective_risk"].value is None


@pytest.mark.requirement("SP-031")
def test_empty_prediction_cohort_returns_null_rates():
    from selective_prediction.contracts import OutcomeBatch, PredictionBatch
    from selective_prediction.evaluation import SharedPredictionEvaluator

    metrics = SharedPredictionEvaluator().evaluate(
        PredictionBatch((), ()),
        OutcomeBatch(()),
    )
    values = {item.name: item for item in metrics.items}
    assert {"accuracy", "coverage", "selective_risk"}.issubset(values)
    assert values["accuracy"].value is None
    assert values["coverage"].value is None
    assert values["coverage"].denominator == 0
    assert values["selective_risk"].value is None
    assert values["selective_risk"].denominator == 0
