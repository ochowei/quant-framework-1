"""Characterization tests for decision-only method adapters."""

import importlib.util

import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when


@scenario(
    "../features/shared-method-adapters.feature",
    "Confidence decisions omit realized values",
)
@pytest.mark.requirement("SP-028", "SP-034", "SP-035")
def test_confidence_adapter_contract():
    pass


@given("legacy confidence rows with an accepted and a rejected prediction", target_fixture="confidence_rows")
def confidence_rows():
    return pd.DataFrame(
        [
            {
                "instrument": "XYZ",
                "decision_date": "2026-01-02",
                "target_start": "2026-01-02",
                "target_end": "2026-01-05",
                "checkpoint": "2026-01-01",
                "prediction": 1,
                "confidence": 0.9,
                "model": "random_forest",
                "threshold": 0.8,
                "accepted": True,
                "actual": 0.02,
            },
            {
                "instrument": "XYZ",
                "decision_date": "2026-01-05",
                "target_start": "2026-01-05",
                "target_end": "2026-01-06",
                "checkpoint": "2026-01-05",
                "prediction": 0,
                "confidence": 0.7,
                "model": "svc_rbf",
                "threshold": 0.8,
                "accepted": False,
                "actual": -0.01,
            },
        ]
    )


@when("the rows are adapted to a PredictionBatch", target_fixture="confidence_batch")
def adapt_confidence_rows(confidence_rows):
    spec = importlib.util.find_spec("selective_prediction.adapters")
    assert spec is not None, "shared method adapters are not implemented"
    from selective_prediction.adapters import confidence_batch

    return confidence_batch(confidence_rows)


@then("calibration details remain available and actual outcomes are absent")
def verify_confidence_batch(confidence_batch):
    from selective_prediction.contracts import to_primitive

    result = to_primitive(confidence_batch)
    assert len(result["predictions"]) == 2
    assert result["predictions"][0]["reliability"]["unit"] == "confidence_score"
    assert result["predictions"][0]["diagnostics"]["threshold"] == 0.8
    assert [item["status"] for item in result["selections"]] == [
        "accepted",
        "rejected",
    ]
    assert "actual" not in str(result)


@scenario(
    "../features/shared-method-adapters.feature",
    "VARD non-candidates remain distinct from rejection",
)
@pytest.mark.requirement("SP-029", "SP-035")
def test_vard_adapter_non_candidate_semantics():
    pass


@given("legacy VARD rows with and without a downside defense candidate", target_fixture="vard_rows")
def vard_rows():
    return pd.DataFrame(
        [
            {
                "instrument": "XYZ",
                "decision_date": "2026-01-30",
                "target_start": "2026-01-30",
                "target_end": "2026-02-27",
                "checkpoint": "2026-01-29",
                "prediction": 0.01,
                "actual": 0.02,
                "aleatoric": 0.4,
                "epistemic": 0.2,
                "aleatoric_rank": 0.5,
                "epistemic_rank": 0.4,
                **{f"accepted_{key}": False for key in "ABCD"},
            },
            {
                "instrument": "XYZ",
                "decision_date": "2026-02-27",
                "target_start": "2026-02-27",
                "target_end": "2026-03-31",
                "checkpoint": "2026-02-26",
                "prediction": -0.01,
                "actual": -0.02,
                "aleatoric": 0.8,
                "epistemic": 0.3,
                "aleatoric_rank": 0.9,
                "epistemic_rank": 0.4,
                "accepted_A": True,
                "accepted_B": False,
                "accepted_C": True,
                "accepted_D": False,
            },
        ]
    )


@when("each VARD ablation is adapted to a PredictionBatch", target_fixture="vard_batches")
def adapt_vard_rows(vard_rows):
    spec = importlib.util.find_spec("selective_prediction.adapters")
    assert spec is not None, "shared method adapters are not implemented"
    from selective_prediction.adapters import vard_batches

    return {variant: vard_batches(vard_rows, variant) for variant in "ABCD"}


@then("non-candidates and reliability rejections have distinct statuses")
def verify_vard_batches(vard_batches):
    assert vard_batches["A"].selections[0].status.value == "not_a_candidate"
    assert vard_batches["A"].selections[1].status.value == "accepted"
    assert vard_batches["B"].selections[1].status.value == "rejected"
