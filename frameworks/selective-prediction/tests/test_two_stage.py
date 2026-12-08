from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json

import numpy as np
import pandas as pd
import pytest
import yaml
from pytest_bdd import given, parsers, scenario, then, when
from selective_prediction.cli import parser as cli_parser
from selective_prediction.data import load_prices

FEATURE = "../features/two-stage-selection.feature"


@scenario(
    FEATURE,
    "An approved fine-tuned checkpoint stays distinct from its base model",
)
def test_approved_fine_tuned_checkpoint_identity():
    pass


@given(
    "a pinned Chronos base and an explicitly approved fine-tuned checkpoint",
    target_fixture="approved_primary_config",
)
def approved_primary_config():
    return {
        "model_id": "amazon/chronos-t5-large",
        "revision": "a" * 40,
        "samples": 30,
        "approved_checkpoint": {
            "model_id": "research/chronos-t5-large-approved",
            "revision": "b" * 40,
            "base_model_id": "amazon/chronos-t5-large",
            "approval_reference": "approval-record-42",
        },
    }


@when("the primary model source is resolved", target_fixture="approved_primary_source")
def approved_primary_source(approved_primary_config):
    return _two_stage().resolve_primary_source(approved_primary_config)


@then(
    "it records the checkpoint and base identity without exposing its approval reference"
)
def approved_source_is_explicit(approved_primary_source):
    assert approved_primary_source["kind"] == "approved_fine_tuned"
    assert approved_primary_source["fine_tuned"] is True
    assert approved_primary_source["model_id"] == "research/chronos-t5-large-approved"
    assert approved_primary_source["revision"] == "b" * 40
    assert approved_primary_source["base_model_id"] == "amazon/chronos-t5-large"
    assert approved_primary_source["approval_reference_present"] is True
    assert "approval_reference" not in approved_primary_source


def _two_stage():
    module_spec = importlib.util.find_spec("selective_prediction.two_stage")
    assert module_spec is not None, "Two-Stage behavior is not implemented"
    return importlib.import_module("selective_prediction.two_stage")


def _daily_prices(count: int = 120) -> pd.Series:
    dates = pd.bdate_range("2020-01-01", periods=count)
    returns = np.resize(np.array([0.003, -0.001, 0.002, -0.004, 0.0]), count)
    values = 100 * np.cumprod(1 + returns)
    return pd.Series(values, index=dates, name="close")


@scenario(FEATURE, "Labels that cross a stage boundary are not mature for that stage")
def test_two_stage_label_maturity():
    pass


@given(
    "daily observations with a seven-session forward target",
    target_fixture="price_series",
)
def price_series():
    return _daily_prices()


@when("chronological stage boundaries are applied", target_fixture="stage_data")
def stage_data(price_series):
    api = _two_stage()
    windows = api.build_windows(
        price_series, lookback=90, horizon=7, movement_threshold=0.002
    )
    splits = api.build_split_plan(
        len(price_series), windows.decision_indices, windows.target_indices
    )
    return windows, splits


@then("every training and validation label matures before the next stage begins")
def labels_mature(stage_data):
    windows, splits = stage_data
    boundaries = splits["boundaries"]
    indices = splits["indices"]
    for stage, end_name in (
        ("m1_training", "m1_training_end"),
        ("m1_validation", "m1_validation_end"),
        ("m2_training", "m2_training_end"),
        ("m2_model_validation", "m2_model_validation_end"),
        ("m2_threshold_validation", "m2_threshold_validation_end"),
    ):
        assert np.all(windows.target_indices[indices[stage]] < boundaries[end_name])


@scenario(FEATURE, "Later prices cannot change an earlier frozen prediction")
def test_two_stage_future_perturbation():
    pass


@given(
    "a fixed information cutoff and a pinned Chronos source",
    target_fixture="fixed_windows",
)
def fixed_windows():
    api = _two_stage()
    prices = _daily_prices(120)
    return api, api.build_windows(prices, 90, 7, 0.002)


@when("later prices are appended or perturbed", target_fixture="extended_windows")
def extended_windows(fixed_windows):
    api, earlier = fixed_windows
    prices = _daily_prices(120)
    future = pd.Series(
        [75.0, 145.0, 33.0, 215.0, 68.0, 310.0, 12.0, 450.0, 22.0, 520.0],
        index=pd.bdate_range(prices.index[-1] + pd.offsets.BDay(1), periods=10),
    )
    extended = pd.concat([prices, future])
    return earlier, api.build_windows(extended, 90, 7, 0.002)


@then(
    "the earlier feature window prediction and frozen direction thresholds are unchanged"
)
def earlier_outputs_unchanged(fixed_windows, extended_windows):
    api, _ = fixed_windows
    earlier, extended = extended_windows
    np.testing.assert_array_equal(
        earlier.decision_indices,
        extended.decision_indices[: len(earlier.decision_indices)],
    )
    np.testing.assert_array_equal(
        earlier.windows, extended.windows[: len(earlier.windows)]
    )
    np.testing.assert_array_equal(earlier.labels[:24], extended.labels[:24])
    p_up = np.linspace(0.1, 0.9, 100)
    p_down = np.linspace(0.9, 0.1, 100)
    calibration_before = api.calibrate_direction_thresholds(
        p_up[:20], p_down[:20], earlier.labels[:20]
    )
    calibration_after = api.calibrate_direction_thresholds(
        p_up[:20], p_down[:20], extended.labels[:20]
    )
    assert calibration_before == calibration_after
    prediction_before = api.classify_directions(
        p_up[20:24], p_down[20:24], **calibration_before
    )
    prediction_after = api.classify_directions(
        p_up[20:24], p_down[20:24], **calibration_after
    )
    np.testing.assert_array_equal(prediction_before, prediction_after)

    validation_prediction_before = api.classify_directions(
        p_up[:20], p_down[:20], **calibration_before
    )
    validation_prediction_after = api.classify_directions(
        p_up[:20], p_down[:20], **calibration_after
    )
    reliability_scores = np.linspace(0.05, 0.95, 100)
    gate_before = api.select_reliability_threshold(
        reliability_scores[:20],
        validation_prediction_before == earlier.labels[:20],
        risk_cap=1.0,
    )
    gate_after = api.select_reliability_threshold(
        reliability_scores[:20],
        validation_prediction_after == extended.labels[:20],
        risk_cap=1.0,
    )
    assert gate_before == gate_after
    accepted_before = api.apply_reliability_threshold(
        reliability_scores[20:24], gate_before
    )
    accepted_after = api.apply_reliability_threshold(
        reliability_scores[20:24], gate_after
    )
    np.testing.assert_array_equal(accepted_before, accepted_after)


@scenario(FEATURE, "Direction cutoffs are calibrated separately on M1 validation")
def test_direction_cutoffs_are_validation_only():
    pass


@given(
    "distinct Up and Down probability samples and validation labels",
    target_fixture="direction_data",
)
def direction_data():
    return (
        np.array([0.9, 0.6, 0.3, 0.3, 0.4, 0.1]),
        np.array([0.1, 0.2, 0.9, 0.7, 0.6, 0.5]),
        np.array([1, 1, -1, -1, 0, 0], dtype=np.int8),
    )


@when("M1 direction cutoffs are calibrated", target_fixture="direction_cutoffs")
def direction_cutoffs(direction_data):
    return _two_stage().calibrate_direction_thresholds(*direction_data)


@then("the cutoffs are frozen before M2 training and test evaluation")
def cutoff_pair_is_explicit(direction_cutoffs):
    assert set(direction_cutoffs) == {"tau_up", "tau_down"}
    assert np.isfinite(direction_cutoffs["tau_up"])
    assert np.isfinite(direction_cutoffs["tau_down"])
    assert direction_cutoffs["tau_up"] != direction_cutoffs["tau_down"]


@scenario(FEATURE, "Reliability labels are grouped by M1 direction")
def test_direction_separated_reliability_targets():
    pass


@given(
    "frozen Up and Down M1 signals with Up Down and Same outcomes",
    target_fixture="signal_labels",
)
def signal_labels():
    return np.array([1, -1, 1, -1, 0]), np.array([1, -1, 0, 0, 1], dtype=np.int8)


@when("the M2 reliability targets are built", target_fixture="reliability_targets")
def reliability_targets(signal_labels):
    return _two_stage().reliability_targets(*signal_labels)


@then(
    "each directional model receives only its side and Same outcomes count as incorrect calls"
)
def directional_targets_are_correct(reliability_targets):
    up_mask, up_target = reliability_targets[1]
    down_mask, down_target = reliability_targets[-1]
    np.testing.assert_array_equal(up_mask, [True, False, True, False, False])
    np.testing.assert_array_equal(up_target, [True, False])
    np.testing.assert_array_equal(down_mask, [False, True, False, True, False])
    np.testing.assert_array_equal(down_target, [True, False])


@scenario(FEATURE, "Each supported reliability architecture can be selected")
def test_two_stage_variants():
    pass


@given("a Two-Stage configuration", target_fixture="variant_config")
def variant_config():
    return {"variant": "baseline"}


@when(
    parsers.parse("the reliability variant is {variant}"),
    target_fixture="selected_variant",
)
def selected_variant(variant_config, variant):
    api = _two_stage()
    if variant not in api.supported_reliability_variants():
        raise AssertionError(f"Unsupported reliability variant: {variant}")
    return variant


@then("the configured CNN Transformer architecture is used")
def variant_is_supported(selected_variant):
    assert selected_variant in {"baseline", "revin", "revin_learned_pe"}


@scenario(
    FEATURE,
    "No feasible validation operating point rejects every signal in the group",
)
def test_infeasible_gate_abstains():
    pass


@given(
    "validation scores that cannot meet the risk and minimum coverage limits",
    target_fixture="gate_data",
)
def infeasible_gate_data():
    return np.array([0.1, 0.2, 0.3, 0.4]), np.array([False, False, False, False])


@when("the reliability threshold is selected", target_fixture="operating_point")
def operating_point(gate_data):
    return _two_stage().select_reliability_threshold(
        *gate_data, risk_cap=0.20, minimum_coverage=0.05
    )


@then("the group has no feasible threshold and every test signal is rejected")
def infeasible_group_rejects(operating_point):
    assert operating_point["feasible"] is False
    assert operating_point["threshold"] is None
    accepted = _two_stage().apply_reliability_threshold(
        np.array([0.99, 0.9]), operating_point
    )
    np.testing.assert_array_equal(accepted, [False, False])


@scenario(
    FEATURE, "Zero M1 directional signals produce no fabricated reliability score"
)
def test_zero_m1_signals_have_undefined_metrics():
    pass


@given("a test block with no M1 Up or Down signals", target_fixture="zero_signal_data")
def zero_signal_data():
    return np.zeros(3, dtype=np.int8), np.array([0, 1, -1], dtype=np.int8)


@when("Two-Stage selection is evaluated", target_fixture="zero_signal_metrics")
def zero_signal_metrics(zero_signal_data):
    direction, truth = zero_signal_data
    return _two_stage().selection_metrics(
        direction, truth, np.zeros(len(direction), dtype=bool)
    )


@then(
    "the group accepts zero signals and reports null reliability metrics with an explicit denominator"
)
def zero_metrics_are_explicit(zero_signal_metrics):
    assert zero_signal_metrics["accepted"] == 0
    assert zero_signal_metrics["m2_coverage_denominator"] == 0
    assert zero_signal_metrics["m2_coverage"] is None
    assert zero_signal_metrics["selective_risk"] is None
    assert zero_signal_metrics["mean_reliability"] is None


@scenario(
    FEATURE, "A registered input keeps its PIT status separate from engineering output"
)
def test_registered_snapshot_pit_status_is_preserved():
    pass


@given(
    "a byte verified registered daily Snapshot with unknown point in time availability",
    target_fixture="snapshot_files",
)
def snapshot_files(tmp_path):
    raw = b"Date,Close\n2020-01-01,100\n2020-01-02,101\n"
    digest = hashlib.sha256(raw).hexdigest()
    members = [{"path": "etfs/SPY.csv", "sha256": digest}]
    manifest = {
        "id": "snapshot-test",
        "dataset_version": "1.0",
        "source_id": "yahoo-finance",
        "hash_scope": "manifest",
        "sha256": hashlib.sha256(
            json.dumps(
                members, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
        ).hexdigest(),
        "members": members,
        "validation": {"integrity": "passed", "point_in_time": "unverified"},
    }
    path = tmp_path / "SPY.csv"
    path.write_bytes(raw)
    manifest_path = tmp_path / "snapshot.yaml"
    manifest_path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return path, manifest_path


@when("a Two-Stage exploration is run", target_fixture="snapshot_provenance")
def snapshot_provenance(snapshot_files):
    path, manifest = snapshot_files
    return load_prices(path, manifest, "Close", member="etfs/SPY.csv")[1]


@then(
    "the output identifies the Snapshot and retains point in time status as unverified"
)
def snapshot_pit_stays_unverified(snapshot_provenance):
    assert snapshot_provenance["snapshot"] == "snapshot-test"
    assert snapshot_provenance["point_in_time"] == "unverified"
    assert len(snapshot_provenance["input_digest"]) == 64


@scenario(FEATURE, "The Two-Stage CLI exposes explicit Snapshot and config inputs")
def test_two_stage_cli_contract():
    pass


@given(
    "the registered daily Snapshot command inputs", target_fixture="two_stage_parser"
)
def two_stage_parser():
    return cli_parser()


@when(
    "the selective prediction command line is inspected", target_fixture="method_action"
)
def method_action(two_stage_parser):
    return next(
        action for action in two_stage_parser._actions if action.dest == "method"
    )


@then("the Two-Stage method and runtime options are available")
def two_stage_method_options(two_stage_parser, method_action):
    assert "two-stage" in method_action.choices
    option_strings = {
        option
        for action in two_stage_parser._actions
        for option in action.option_strings
    }
    assert "--config" in option_strings
    assert "--device" in option_strings


@pytest.mark.requirement("SP-019")
def test_primary_source_requires_a_pinned_identity():
    api = _two_stage()
    public = api.resolve_primary_source(
        {
            "model_id": "amazon/chronos-t5-tiny",
            "revision": "29d808298f1a62493e7b9a5e08529d0d930fa189",
            "samples": 30,
        }
    )
    assert public["kind"] == "public_pretrained"
    assert public["model_id"] == "amazon/chronos-t5-tiny"
    assert public["revision"] == "29d808298f1a62493e7b9a5e08529d0d930fa189"
    assert public["fine_tuned"] is False
    with pytest.raises(ValueError, match="revision"):
        api.resolve_primary_source(
            {"model_id": "amazon/chronos-t5-tiny", "revision": None}
        )
    with pytest.raises(ValueError, match="approval"):
        api.resolve_primary_source(
            {
                "model_id": "amazon/chronos-t5-tiny",
                "revision": "29d808298f1a62493e7b9a5e08529d0d930fa189",
                "approved_checkpoint": {
                    "model_id": "private/chronos-large",
                    "revision": "a" * 40,
                    "approval_reference": "",
                },
            }
        )


@pytest.mark.requirement("SP-023")
def test_validation_threshold_uses_m1_signal_denominator_and_limits():
    api = _two_stage()
    point = api.select_reliability_threshold(
        np.array([0.9, 0.8, 0.2, 0.1]),
        np.array([True, True, False, False]),
        risk_cap=0.20,
        minimum_coverage=0.50,
    )
    assert point["feasible"] is True
    assert point["threshold"] == pytest.approx(0.8)
    assert point["validation_coverage"] == pytest.approx(0.5)
    assert point["validation_risk"] == pytest.approx(0.0)


@pytest.mark.requirement("SP-024")
def test_two_stage_prediction_record_keeps_common_fields_and_scores():
    record = _two_stage().prediction_record(
        instrument="SPY",
        decision_date="2020-01-02",
        target_start_date="2020-01-02",
        target_end_date="2020-01-13",
        variant="revin",
        p_up=0.8,
        p_down=0.1,
        primary_direction=1,
        reliability_score=0.7,
        accepted=True,
        abstention_reason=None,
    )
    assert record["instrument"] == "SPY"
    assert record["decision_date"] == "2020-01-02"
    assert record["target_start_date"] == "2020-01-02"
    assert record["target_end_date"] == "2020-01-13"
    assert record["method"] == "two-stage"
    assert record["variant"] == "revin"
    assert record["reliability_score"] == pytest.approx(0.7)
    assert record["accepted"] is True


@pytest.mark.requirement("SP-024")
def test_selection_metrics_declare_distinct_coverage_denominators():
    metrics = _two_stage().selection_metrics(
        np.array([1, 0, -1, 1], dtype=np.int8),
        np.array([1, -1, -1, 0], dtype=np.int8),
        np.array([True, False, True, False]),
    )
    assert metrics["valid_prediction_denominator"] == 4
    assert metrics["m1_directional_signals"] == 3
    assert metrics["m1_coverage"] == pytest.approx(0.75)
    assert metrics["m2_coverage_denominator"] == 3
    assert metrics["accepted"] == 2
    assert metrics["m2_coverage"] == pytest.approx(2 / 3)


@pytest.mark.requirement("SP-025")
def test_two_stage_cli_exposes_explicit_runtime_options():
    cli = cli_parser()
    method_action = next(action for action in cli._actions if action.dest == "method")
    options = {option for action in cli._actions for option in action.option_strings}
    assert "two-stage" in method_action.choices
    assert "--config" in options
    assert "--device" in options


@scenario(
    FEATURE,
    "Each prediction identifies its observation window and label maturity",
)
def test_two_stage_prediction_time_contract():
    pass


@given(
    "a sample with a 90-session observation window and seven-session target",
    target_fixture="time_contract_sample",
)
def time_contract_sample():
    return _two_stage(), _daily_prices(130)


@when("its common prediction output is assembled", target_fixture="time_contract_data")
def time_contract_data(time_contract_sample):
    api, prices = time_contract_sample
    windows = api.build_windows(
        prices, lookback=90, horizon=7, movement_threshold=0.002
    )
    return api, windows, prices


@then(
    "the observation bounds, decision, target interval and label maturity are explicit"
)
def time_contract_output_is_explicit(time_contract_data):
    api, windows, prices = time_contract_data
    assert hasattr(windows, "observation_window_start_dates"), (
        "Each Two-Stage sample must expose its 90-session observation window"
    )
    sample_index = 0
    decision_index = int(windows.decision_indices[sample_index])
    expected_start = str(prices.index[decision_index - 89].date())
    expected_decision = str(windows.decision_dates[sample_index].date())
    expected_target_end = str(windows.target_end_dates[sample_index].date())
    record = api.prediction_record(
        instrument="SPY",
        observation_window_start_date=expected_start,
        observation_window_end_date=expected_decision,
        decision_date=expected_decision,
        target_start_date=expected_decision,
        target_end_date=expected_target_end,
        variant="baseline",
        p_up=0.8,
        p_down=0.1,
        primary_direction=1,
        reliability_score=0.7,
        reliability_threshold=0.65,
        accepted=True,
        abstention_reason=None,
    )
    assert record["observation_window_start_date"] == expected_start
    assert record["observation_window_end_date"] == expected_decision
    assert record["decision_date"] == expected_decision
    assert record["target_start_date"] == expected_decision
    assert record["target_end_date"] == expected_target_end
    assert record["label_maturity_date"] == expected_target_end


@pytest.mark.requirement("SP-020")
def test_two_stage_split_plan_purges_each_stage_boundary():
    api = _two_stage()
    prices = _daily_prices(500)
    windows = api.build_windows(
        prices, lookback=90, horizon=7, movement_threshold=0.002
    )
    split = api.build_split_plan(
        len(prices), windows.decision_indices, windows.target_indices
    )
    for stage, boundary_name in (
        ("m1_training", "m1_training_end"),
        ("m1_validation", "m1_validation_end"),
        ("m2_training", "m2_training_end"),
        ("m2_model_validation", "m2_model_validation_end"),
        ("m2_threshold_validation", "m2_threshold_validation_end"),
    ):
        assert np.all(
            windows.target_indices[split["indices"][stage]]
            < split["boundaries"][boundary_name]
        )


@pytest.mark.requirement("SP-021")
def test_m1_direction_thresholds_are_calibrated_from_validation_values():
    api = _two_stage()
    p_up = np.array([0.91, 0.81, 0.61, 0.41, 0.31, 0.21])
    p_down = np.array([0.12, 0.22, 0.32, 0.72, 0.82, 0.92])
    truth = np.array([1, 1, 1, -1, -1, -1], dtype=np.int8)
    thresholds = api.calibrate_direction_thresholds(p_up, p_down, truth)
    assert thresholds == {
        "tau_up": pytest.approx(0.61),
        "tau_down": pytest.approx(0.72),
    }


@pytest.mark.requirement("SP-022")
def test_all_reliability_variants_and_direction_specific_labels_are_available():
    api = _two_stage()
    assert api.supported_reliability_variants() == (
        "baseline",
        "revin",
        "revin_learned_pe",
    )
    direction = np.array([1, -1, 1, -1, 0], dtype=np.int8)
    truth = np.array([1, -1, 0, 0, 1], dtype=np.int8)
    targets = api.reliability_targets(direction, truth)
    assert targets[1][0].sum() == 2
    np.testing.assert_array_equal(targets[1][1], [True, False])
    assert targets[-1][0].sum() == 2
    np.testing.assert_array_equal(targets[-1][1], [True, False])
