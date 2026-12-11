"""Characterization tests for decision-only method adapters."""

import importlib.util
from datetime import date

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


@given(
    "legacy confidence rows with an accepted and a rejected prediction",
    target_fixture="confidence_rows",
)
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


@given(
    "legacy VARD rows with and without a downside defense candidate",
    target_fixture="vard_rows",
)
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


@when(
    "each VARD ablation is adapted to a PredictionBatch", target_fixture="vard_batches"
)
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


@pytest.mark.requirement("SP-028", "SP-035")
def test_shmm_adapter_preserves_all_method_identities():
    from selective_prediction.adapters import shmm_batch

    methods = ("naive", "rli", "rr-original", "rr-approximation", "ambiguity")
    frame = pd.DataFrame(
        [
            {
                "instrument": "XYZ",
                "method": method,
                "method_label": method,
                "decision_date": "2026-01-02",
                "information_cutoff": "2026-01-02",
                "target_start": "2026-01-02",
                "target_end": "2026-01-05",
                "training_cutoff": "2025-12-31",
                "prediction": None if method == "ambiguity" else 1,
                "accepted": method != "ambiguity",
                "actual": 0.01,
                "actual_direction": 1,
                "expected_rejection_probability": 0.2,
                "training_expected_rejection_rate": 0.2,
                "abstention_reason": "threshold_unavailable"
                if method == "ambiguity"
                else None,
            }
            for method in methods
        ]
    )
    batch = shmm_batch(frame)
    assert [item.method_id for item in batch.predictions] == [
        f"shmm.{method}" for method in methods
    ]
    assert batch.selections[-1].status.value == "abstained"
    assert all("actual" not in str(item.diagnostics) for item in batch.predictions)


@pytest.mark.requirement("SP-024", "SP-028", "SP-035")
def test_two_stage_adapter_keeps_variants_and_infeasible_threshold_reason():
    from selective_prediction.adapters import two_stage_batch

    batch = two_stage_batch(
        pd.DataFrame(
            [
                {
                    "instrument": "QQQ",
                    "observation_window_start_date": "2025-09-01",
                    "observation_window_end_date": "2025-12-31",
                    "decision_date": "2025-12-31",
                    "target_start_date": "2025-12-31",
                    "target_end_date": "2026-01-12",
                    "variant": "revin",
                    "p_up": 0.7,
                    "p_down": 0.1,
                    "primary_direction": 1,
                    "reliability_score": None,
                    "reliability_threshold": None,
                    "accepted": False,
                    "abstention_reason": "no_feasible_validation_threshold",
                    "truth": 1,
                    "realized_return": 0.02,
                }
            ]
        )
    )
    assert batch.predictions[0].variant_id == "revin"
    assert batch.predictions[0].diagnostics["p_up"] == 0.7
    assert batch.selections[0].status.value == "abstained"
    assert "realized_return" not in str(batch)


@pytest.mark.requirement("SP-028", "SP-035")
def test_confidence_and_vard_keep_decision_and_training_cutoffs_separate():
    from selective_prediction.adapters import confidence_batch, vard_batches

    confidence = confidence_batch(
        pd.DataFrame(
            [
                {
                    "instrument": "XYZ",
                    "decision_date": "2026-01-05",
                    "target_start": "2026-01-05",
                    "target_end": "2026-01-06",
                    "checkpoint": "2026-01-02",
                    "prediction": 1,
                    "confidence": 0.9,
                    "model": "random_forest",
                    "threshold": 0.8,
                    "accepted": True,
                }
            ]
        )
    )
    vard = vard_batches(
        pd.DataFrame(
            [
                {
                    "instrument": "XYZ",
                    "decision_date": "2026-01-05",
                    "target_start": "2026-01-05",
                    "target_end": "2026-02-05",
                    "checkpoint": "2026-01-02",
                    "prediction": -0.01,
                    "aleatoric": 0.4,
                    "epistemic": 0.3,
                    "aleatoric_rank": 0.5,
                    "epistemic_rank": 0.4,
                    **{f"accepted_{variant}": True for variant in "ABCD"},
                }
            ]
        ),
        "A",
    )
    for prediction in (confidence.predictions[0], vard.predictions[0]):
        assert prediction.decision_time == date.fromisoformat("2026-01-05")
        assert prediction.information_cutoff == prediction.decision_time
        assert prediction.training_cutoff == date.fromisoformat("2026-01-02")
