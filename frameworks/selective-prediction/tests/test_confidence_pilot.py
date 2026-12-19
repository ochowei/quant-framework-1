"""Acceptance and contract tests for Confidence Pilot (SP-065, SP-066)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.confidence import confidence


def _import_confidence_multi_quantile():
    from selective_prediction.confidence import confidence_multi_quantile

    return confidence_multi_quantile


def _import_pilot():
    from selective_prediction import confidence_pilot

    return confidence_pilot


def _make_synthetic_prices(
    start: str = "2012-01-01", end: str = "2020-12-31", seed: int = 2026
) -> pd.Series:
    dates = pd.bdate_range(start, end)
    rng = np.random.default_rng(seed)
    values = 100.0 * np.exp(rng.normal(0.0002, 0.01, len(dates)).cumsum())
    return pd.Series(values, index=dates, name="Close")


def _write_single_manifest(csv_path: Path, manifest_path: Path, member: str) -> str:
    raw = csv_path.read_bytes()
    member_sha = hashlib.sha256(raw).hexdigest()
    members = [{"path": member, "sha256": member_sha}]
    canonical = json.dumps(
        members, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    manifest_sha = hashlib.sha256(canonical.encode()).hexdigest()
    manifest_path.write_text(
        "\n".join(
            [
                "id: synthetic-spy-test",
                "dataset_version: '1.0'",
                "source_id: synthetic-test",
                f"sha256: {manifest_sha}",
                "hash_scope: manifest",
                "validation:",
                "  integrity: passed",
                "  point_in_time: unverified",
                "members:",
                f"- path: {member}",
                f"  sha256: {member_sha}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return member_sha


@pytest.fixture
def bdd_state() -> dict:
    return {}


# ---------------------------------------------------------------------------
# Gherkin Scenarios (SP-065, SP-066)
# ---------------------------------------------------------------------------


@scenario(
    "../features/confidence-pilot.feature",
    "Shared multi-quantile confidence prediction stream across C00 through C05 without future leakage",
)
def test_bdd_shared_multi_quantile_stream():
    pass


@scenario(
    "../features/confidence-pilot.feature",
    "Matched random diagnostic controls and paired circular moving-block bootstrap evaluation",
)
def test_bdd_random_controls_and_bootstrap():
    pass


@scenario(
    "../features/confidence-pilot.feature",
    "End-to-end Confidence Pilot runner separates decisions from outcomes and records provenance",
)
def test_bdd_confidence_pilot_runner(tmp_path):
    pass


@given(
    "a synthetic daily price series spanning warmup and multiple 126-session evaluation blocks"
)
def given_synthetic_prices(bdd_state):
    bdd_state["prices"] = _make_synthetic_prices("2016-01-01", "2021-01-08", seed=123)


@when("confidence_multi_quantile runs with quantiles C00 through C05 and a fixed seed")
def when_run_multi_quantile(bdd_state):
    fn = _import_confidence_multi_quantile()
    cases = {
        "C00": None,
        "C01": 0.50,
        "C02": 0.70,
        "C03": 0.80,
        "C04": 0.90,
        "C05": 0.95,
    }
    bdd_state["cases"] = cases
    bdd_state["result"] = fn(
        bdd_state["prices"], "SPY", "2020-01-02", "2020-12-31", seed=42, quantiles=cases
    )


@then(
    "all six cases share identical model predictions, confidence scores, and winning estimators"
)
def then_shared_predictions(bdd_state):
    preds, cal = bdd_state["result"]
    assert len(preds) > 0
    for col in ("prediction", "confidence", "model", "checkpoint"):
        assert col in preds.columns
    for case_id in bdd_state["cases"]:
        assert f"accepted_{case_id}" in preds.columns
        assert f"threshold_{case_id}" in preds.columns
    # C00 is non-selective: always accepted.
    assert preds["accepted_C00"].all()
    assert not cal.empty


@then(
    "per-block calibration scores and frozen thresholds match the historical calibration sample"
)
def then_calibration_matches(bdd_state):
    preds, cal = bdd_state["result"]
    for checkpoint, group in cal.groupby("checkpoint"):
        scores = group["calibration_score"].to_numpy()
        block_rows = preds.loc[preds["checkpoint"] == checkpoint]
        for case_id, q in bdd_state["cases"].items():
            if q is None:
                assert block_rows[f"accepted_{case_id}"].all()
            else:
                expected_thr = float(np.quantile(scores, q))
                assert np.allclose(
                    block_rows[f"threshold_{case_id}"].to_numpy(), expected_thr
                )
                assert (
                    block_rows[f"accepted_{case_id}"]
                    == (block_rows["confidence"] >= expected_thr)
                ).all()


@then(
    "perturbing prices after the first block end leaves first-block predictions and thresholds unchanged"
)
def then_future_perturbation_invariant(bdd_state):
    fn = _import_confidence_multi_quantile()
    preds, _ = bdd_state["result"]
    first_block_end = preds.iloc[125]["decision_date"]
    altered = bdd_state["prices"].copy()
    altered.loc[altered.index > first_block_end] *= 4.0
    perturbed_preds, _ = fn(
        altered,
        "SPY",
        "2020-01-02",
        "2020-12-31",
        seed=42,
        quantiles=bdd_state["cases"],
    )
    cols = [
        "decision_date",
        "checkpoint",
        "prediction",
        "confidence",
        "model",
        "threshold_C04",
        "accepted_C04",
    ]
    pd.testing.assert_frame_equal(
        preds.loc[:125, cols].reset_index(drop=True),
        perturbed_preds.loc[:125, cols].reset_index(drop=True),
    )


@given(
    "realized predictions across retraining blocks with both up and non-up predictions"
)
def given_realized_blocks(bdd_state):
    rng = np.random.default_rng(7)
    n_blocks = 12
    rows = []
    start = pd.Timestamp("2020-01-02")
    idx = 0
    for b in range(n_blocks):
        ckpt = start + pd.offsets.BDay(b * 60)
        for j in range(60):
            dt = start + pd.offsets.BDay(idx)
            pred = 1 if (j % 3 != 0) else 0
            actual = float(rng.normal(0.001, 0.01))
            correct = int(pred == int(actual > 0))
            accepted = j < 10
            rows.append(
                {
                    "decision_date": dt,
                    "checkpoint": ckpt,
                    "prediction": pred,
                    "actual": actual,
                    "correct": correct,
                    "accepted": accepted,
                }
            )
            idx += 1
    bdd_state["eval_df"] = pd.DataFrame(rows)


@when(
    "Random-Coverage, Random-Direction, and paired circular moving-block bootstrap run with fixed seeds"
)
def when_run_controls_and_bootstrap(bdd_state):
    pilot = _import_pilot()
    df = bdd_state["eval_df"]
    bdd_state["rc"] = pilot.compute_random_controls(
        df, accepted_col="accepted", n_draws=1000, seed=20261219
    )
    bdd_state["hyp"] = pilot.evaluate_hypotheses(
        df,
        accepted_col="accepted",
        bootstrap_resamples=200,
        block_lengths=(10, 20, 60),
        primary_block_length=20,
        seed=20261220,
    )


@then("Random-Coverage matches accepted counts within each retraining block")
def then_rc_matches_blocks(bdd_state):
    rc = bdd_state["rc"]["random_coverage"]
    assert rc["n_draws"] == 1000
    assert rc["seed"] == 20261219
    assert rc["expected_error_rate"] is not None
    assert len(rc["draw_error_rates_summary"]) > 0
    assert rc["matched_total_accepted"] == int(bdd_state["eval_df"]["accepted"].sum())


@then(
    "Random-Direction matches both accepted counts and predicted direction counts within each retraining block"
)
def then_rd_matches_blocks(bdd_state):
    rd = bdd_state["rc"]["random_direction"]
    assert rd["n_draws"] == 1000
    assert rd["seed"] == 20261219
    assert rd["expected_error_rate"] is not None
    assert rd["identifiable"] is True
    assert rd["matched_total_accepted"] == int(bdd_state["eval_df"]["accepted"].sum())


@then(
    "H01 through H03 report analytical expectations, 95% CIs, Bonferroni 98.333% CIs, invalid resample ratios, and screening verdicts"
)
def then_hypotheses_complete(bdd_state):
    hyp = bdd_state["hyp"]
    for key in ("H01", "H02", "H03"):
        entry = hyp["hypotheses"][key]
        assert "point_estimate" in entry
        assert "ci_95" in entry
        assert "ci_98_333_bonferroni" in entry
        assert "invalid_resample_ratio" in entry
        assert "verdict" in entry
        assert entry["verdict"] in {
            "supported",
            "no_positive_evidence",
            "inconclusive",
        }
    assert set(hyp["sensitivity_block_lengths"].keys()) == {"10", "20", "60"}


@given(
    "a byte-verified Snapshot CSV spanning warmup, Research, and Historical OOS windows"
)
def given_snapshot_csv(tmp_path, bdd_state):
    prices = _make_synthetic_prices("2012-01-01", "2020-06-30", seed=99)
    data_dir = tmp_path / "etfs"
    data_dir.mkdir(parents=True)
    csv_path = data_dir / "SPY.csv"
    frame = pd.DataFrame(
        {
            "Date": prices.index.strftime("%Y-%m-%d"),
            "Open": prices.to_numpy(),
            "High": prices.to_numpy(),
            "Low": prices.to_numpy(),
            "Close": prices.to_numpy(),
            "Adj Close": prices.to_numpy(),
            "Volume": 1000000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        }
    )
    frame.to_csv(csv_path, index=False)
    manifest_path = tmp_path / "manifest.yaml"
    _write_single_manifest(csv_path, manifest_path, "etfs/SPY.csv")
    bdd_state["csv_path"] = csv_path
    bdd_state["manifest_path"] = manifest_path
    bdd_state["output_dir"] = tmp_path / "out"


@when("run_confidence_pilot_study executes continuously across the full period")
def when_run_study(bdd_state):
    pilot = _import_pilot()
    bdd_state["run_summary"] = pilot.run_confidence_pilot_study(
        prices_path=bdd_state["csv_path"],
        manifest_path=bdd_state["manifest_path"],
        member="etfs/SPY.csv",
        instrument="SPY",
        price_column="Close",
        research_start="2015-01-01",
        research_end="2019-12-31",
        oos_start="2020-01-01",
        end="2020-06-30",
        output_dir=bdd_state["output_dir"],
        bootstrap_resamples=100,
        random_control_draws=100,
    )


@then(
    "decision-only predictions.csv and separate outcomes.csv are emitted without leaking future labels"
)
def then_decisions_separated(bdd_state):
    out = bdd_state["output_dir"]
    preds = pd.read_csv(out / "predictions.csv")
    outcomes = pd.read_csv(out / "outcomes.csv")
    for forbidden in ("actual", "realized_return", "realized_direction", "correct"):
        assert forbidden not in preds.columns
    assert "prediction_id" in preds.columns
    assert "prediction_id" in outcomes.columns
    assert len(preds) == len(outcomes)
    # Final row has immature label.
    assert pd.isna(outcomes["realized_return"].iloc[-1])


@then(
    "case_metrics.csv, block_diagnostics.csv, return_distributions.csv, random_controls.json, hypotheses.json, run.json, and checksums.json are verified"
)
def then_outputs_verified(bdd_state):
    out = bdd_state["output_dir"]
    required = [
        "predictions.csv",
        "outcomes.csv",
        "case_decisions.csv",
        "calibration_scores.csv",
        "case_metrics.csv",
        "block_diagnostics.csv",
        "return_distributions.csv",
        "risk_coverage.json",
        "random_controls.json",
        "hypotheses.json",
        "run.json",
        "checksums.json",
    ]
    for name in required:
        assert (out / name).is_file(), f"missing {name}"
    checksums = json.loads((out / "checksums.json").read_text(encoding="utf-8"))
    for name, expected in checksums.items():
        actual = hashlib.sha256((out / name).read_bytes()).hexdigest()
        assert actual == expected


@then(
    "run.json discloses PIT unverified status and non-prospective Historical OOS semantics"
)
def then_run_json_discloses(bdd_state):
    run_meta = json.loads(
        (bdd_state["output_dir"] / "run.json").read_text(encoding="utf-8")
    )
    assert run_meta["point_in_time"] == "unverified"
    assert run_meta["historical_oos_is_prospective"] is False
    assert run_meta["price_column"] == "Close"
    assert run_meta["classification"] == "exploration"


# ---------------------------------------------------------------------------
# Direct Requirement Contract Tests (SP-065, SP-066)
# ---------------------------------------------------------------------------


@pytest.mark.requirement("SP-065")
def test_multi_quantile_matches_legacy_confidence_exact():
    fn = _import_confidence_multi_quantile()
    prices = _make_synthetic_prices("2016-01-01", "2020-06-30", seed=17)
    legacy = confidence(
        prices, "SPY", "2020-01-02", "2020-06-30", seed=42, quantile=0.9
    )
    multi, _ = fn(
        prices,
        "SPY",
        "2020-01-02",
        "2020-06-30",
        seed=42,
        quantiles={"C00": None, "C04": 0.9},
    )
    pd.testing.assert_series_equal(
        legacy["prediction"], multi["prediction"], check_names=False
    )
    pd.testing.assert_series_equal(
        legacy["confidence"], multi["confidence"], check_names=False
    )
    pd.testing.assert_series_equal(legacy["model"], multi["model"], check_names=False)
    pd.testing.assert_series_equal(
        legacy["threshold"], multi["threshold_C04"], check_names=False
    )
    pd.testing.assert_series_equal(
        legacy["accepted"], multi["accepted_C04"], check_names=False
    )


@pytest.mark.requirement("SP-065")
def test_zero_acceptance_and_insufficient_sample_never_pass():
    pilot = _import_pilot()
    df = pd.DataFrame(
        {
            "decision_date": pd.bdate_range("2020-01-02", periods=30),
            "checkpoint": pd.Timestamp("2020-01-02"),
            "prediction": [1] * 20 + [0] * 10,
            "actual": [0.01, -0.01] * 15,
            "correct": [1, 0] * 15,
            "accepted": [False] * 30,
        }
    )
    cls_metrics = pilot.classification_metrics(df, accepted_col="accepted")
    assert cls_metrics["selective_risk"] is None
    assert cls_metrics["coverage"] == 0.0

    rc = pilot.compute_random_controls(
        df, accepted_col="accepted", n_draws=50, seed=20261219
    )
    assert rc["random_coverage"]["expected_error_rate"] is None
    assert rc["random_direction"]["expected_error_rate"] is None

    hyp = pilot.evaluate_hypotheses(
        df,
        accepted_col="accepted",
        bootstrap_resamples=100,
        block_lengths=(10, 20, 60),
        primary_block_length=20,
        seed=20261220,
    )
    for key in ("H01", "H02", "H03"):
        assert hyp["hypotheses"][key]["verdict"] == "inconclusive"


@pytest.mark.requirement("SP-065")
def test_fixed_seed_controls_and_bootstrap_reproducible():
    pilot = _import_pilot()
    rng = np.random.default_rng(11)
    rows = []
    start = pd.Timestamp("2020-01-02")
    for idx in range(150):
        ckpt = start + pd.offsets.BDay((idx // 15) * 15)
        pred = int(rng.integers(0, 2))
        actual = float(rng.normal(0.0, 0.01))
        rows.append(
            {
                "decision_date": start + pd.offsets.BDay(idx),
                "checkpoint": ckpt,
                "prediction": pred,
                "actual": actual,
                "correct": int(pred == int(actual > 0)),
                "accepted": idx % 5 == 0,
            }
        )
    df = pd.DataFrame(rows)
    h1 = pilot.evaluate_hypotheses(
        df,
        accepted_col="accepted",
        bootstrap_resamples=100,
        block_lengths=(10, 20, 60),
        primary_block_length=20,
        seed=20261220,
    )
    h2 = pilot.evaluate_hypotheses(
        df,
        accepted_col="accepted",
        bootstrap_resamples=100,
        block_lengths=(10, 20, 60),
        primary_block_length=20,
        seed=20261220,
    )
    assert h1 == h2


@pytest.mark.requirement("SP-065")
def test_classification_metrics_balanced_accuracy_mcc_and_aurc():
    pilot = _import_pilot()
    df = pd.DataFrame(
        {
            "prediction": [1, 1, 0, 0],
            "actual": [0.02, -0.01, -0.03, 0.01],
            "correct": [1, 0, 1, 0],
            "confidence": [0.9, 0.8, 0.7, 0.6],
            "accepted": [True, False, True, False],
        }
    )
    m = pilot.classification_metrics(df, accepted_col="accepted")
    assert m["tp"] == 1 and m["fp"] == 1 and m["tn"] == 1 and m["fn"] == 1
    assert np.isclose(m["accuracy"], 0.5)
    assert np.isclose(m["balanced_accuracy"], 0.5)
    assert np.isclose(m["mcc"], 0.0)
    assert np.isclose(m["selective_risk"], 0.0)
    assert np.isclose(m["coverage"], 0.5)
    assert m["aurc"] is not None


@pytest.mark.requirement("SP-066")
def test_confidence_pilot_cli_requires_inputs(tmp_path):
    from selective_prediction.cli import parser

    cli = parser()
    args = cli.parse_args(
        [
            "confidence-pilot",
            "--prices",
            str(tmp_path / "SPY.csv"),
            "--manifest",
            str(tmp_path / "manifest.yaml"),
            "--instrument",
            "SPY",
            "--output",
            str(tmp_path / "out"),
        ]
    )
    assert args.method == "confidence-pilot"
    assert args.price_column == "Close"
    assert args.random_control_draws == 1000
    assert args.random_control_seed == 20261219
    assert args.bootstrap_resamples == 5000
    assert args.bootstrap_seed == 20261220
    assert args.primary_block_length == 20
