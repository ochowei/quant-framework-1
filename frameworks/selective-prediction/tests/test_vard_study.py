"""VARD shared-stream, matched-control, and independent-run acceptance."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.vard import VardSettings

try:
    from selective_prediction.vard_study import (
        matched_defense_effect,
        run_vard_study,
        selections_from_stream,
        validate_month_batches,
    )
except ImportError:
    matched_defense_effect = run_vard_study = selections_from_stream = (
        validate_month_batches
    ) = None


@scenario(
    "../features/vard-study.feature",
    "A single monthly forecast stream preserves VARD selection and causality",
)
def test_vard_shared_stream_bdd():
    pass


@scenario(
    "../features/vard-study.feature",
    "Matched controls compare the selected months within each time block",
)
def test_vard_matched_control_bdd():
    pass


@scenario(
    "../features/vard-study.feature",
    "Independent executions retain separate evidence and canonical results",
)
def test_vard_independent_execution_bdd():
    pass


@given(
    "a monthly VARD forecast stream with downside and non-candidate forecasts",
    target_fixture="stream",
)
def given_stream():
    return pd.DataFrame(
        [
            {
                "instrument": "X",
                "target_month": "2020-01",
                "prediction": -0.1,
                "aleatoric_rank": 0.6,
                "epistemic_rank": 0.6,
            },
            {
                "instrument": "X",
                "target_month": "2020-02",
                "prediction": -0.2,
                "aleatoric_rank": 0.8,
                "epistemic_rank": 0.1,
            },
            {
                "instrument": "X",
                "target_month": "2020-03",
                "prediction": 0.0,
                "aleatoric_rank": 0.1,
                "epistemic_rank": 0.1,
            },
        ]
    )


@when("the four VARD ablations select from the stream", target_fixture="decisions")
def select_stream(stream):
    assert selections_from_stream is not None, (
        "VARD study selection capability is not implemented"
    )
    return selections_from_stream(stream, threshold=0.6)


@then("all variants retain the same monthly forecasts and D is a subset of B and C")
def same_predictions(stream, decisions):
    assert len(decisions) == 4 * len(stream)
    for _, group in decisions.groupby("target_month"):
        assert group["prediction"].nunique() == 1
    accepted = {
        v: set(g.loc[g.status == "accepted", "target_month"])
        for v, g in decisions.groupby("variant")
    }
    assert accepted["D"] <= accepted["B"] <= accepted["A"]
    assert accepted["D"] <= accepted["C"] <= accepted["A"]
    assert "2020-01" in accepted["D"]


@then("non-candidates remain distinct from rejected defense candidates")
def non_candidates(decisions):
    assert set(decisions.loc[decisions.target_month == "2020-03", "status"]) == {
        "not_a_candidate"
    }
    assert (
        decisions.loc[
            (decisions.target_month == "2020-02") & (decisions.variant == "B"), "status"
        ].item()
        == "rejected"
    )


@given(
    "downside candidates and realized monthly outcomes in two time blocks",
    target_fixture="records",
)
def given_records():
    return pd.DataFrame(
        [
            {
                "target_month": "2020-01",
                "actual": -0.1,
                "accepted_A": True,
                "accepted_B": True,
            },
            {
                "target_month": "2020-02",
                "actual": 0.0,
                "accepted_A": True,
                "accepted_B": False,
            },
            {
                "target_month": "2020-03",
                "actual": 0.1,
                "accepted_A": True,
                "accepted_B": False,
            },
            {
                "target_month": "2021-01",
                "actual": 0.1,
                "accepted_A": True,
                "accepted_B": True,
            },
            {
                "target_month": "2021-02",
                "actual": -0.1,
                "accepted_A": True,
                "accepted_B": False,
            },
        ]
    )


@when("matched VARD effects are evaluated", target_fixture="control")
def compute_control(records):
    assert matched_defense_effect is not None, "VARD matched control is not implemented"
    return matched_defense_effect(
        records, pool_column="accepted_A", selected_column="accepted_B"
    )


@then("the analytical control matches the accepted count within each block")
def check_control(control):
    assert control["candidate_count"] == 5
    assert control["accepted_count"] == 2
    assert control["expected_error"] == pytest.approx(7 / 12)
    assert control["selected_error"] == pytest.approx(0.5)
    assert control["effect"] == pytest.approx(1 / 12)


@then("zero accepted observations have no defined error rate")
def empty_control(records):
    records["accepted_B"] = False
    result = matched_defense_effect(
        records, pool_column="accepted_A", selected_column="accepted_B"
    )
    assert result["accepted_count"] == 0
    assert result["expected_error"] is None and result["effect"] is None


@given(
    "two isolated VARD study executions with identical frozen inputs",
    target_fixture="case",
)
def study_case(tmp_path):
    dates = pd.bdate_range("2018-01-01", "2020-06-05")
    close = 100 * np.exp(np.random.default_rng(10).normal(0, 0.01, len(dates)).cumsum())
    path = tmp_path / "prices.csv"
    pd.DataFrame({"Date": dates.strftime("%Y-%m-%d"), "Close": close}).to_csv(
        path, index=False
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = tmp_path / "snapshot.yaml"
    manifest.write_text(f"id: synthetic\nsource_id: synthetic\nsha256: {digest}\n")
    return path, manifest, tmp_path


@when("each execution trains its own monthly models", target_fixture="runs")
def train_independently(case):
    assert run_vard_study is not None, "VARD study runner is not implemented"
    prices, manifest, tmp_path = case
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    return [
        run_vard_study(
            prices,
            manifest,
            tmp_path / x,
            instrument="X",
            start="2020-01",
            end="2020-03",
            execution_id=x,
            settings=settings,
        )
        for x in ("first", "second")
    ]


@then("their canonical results match and their execution identifiers differ")
def compare_runs(runs):
    assert runs[0]["execution_id"] != runs[1]["execution_id"]
    assert runs[0]["canonical_hashes"] == runs[1]["canonical_hashes"]
    assert runs[0]["trained_months"] > 0 and runs[1]["trained_months"] > 0
    assert runs[0]["checkpoint_cache_hits"] == runs[1]["checkpoint_cache_hits"] == 0


@then("duplicate or missing monthly batches are rejected")
def reject_bad_batches():
    assert validate_month_batches is not None
    one = pd.DataFrame({"target_month": ["2020-01"]})
    with pytest.raises(ValueError, match="duplicate"):
        validate_month_batches([one, one], ["2020-01"])
    with pytest.raises(ValueError, match="missing"):
        validate_month_batches([one], ["2020-01", "2020-02"])


try:
    from selective_prediction.vard_study import (
        causal_allocation_diagnostic,
        evaluate_vard_hypotheses,
        uncertainty_calibration,
    )
except ImportError:
    causal_allocation_diagnostic = evaluate_vard_hypotheses = (
        uncertainty_calibration
    ) = None


@pytest.mark.requirement("SP-070")
def test_five_hypotheses_empty_candidates_and_invalid_bootstraps():
    assert evaluate_vard_hypotheses is not None, (
        "VARD hypothesis evaluation is not implemented"
    )
    records = pd.DataFrame(
        {
            "target_month": ["2020-01", "2020-02", "2020-03"],
            "prediction": [0.1, 0.2, 0.0],
            "actual": [0.0, 0.2, 0.1],
            "accepted_A": [False] * 3,
            "accepted_B": [False] * 3,
            "accepted_C": [False] * 3,
            "accepted_D": [False] * 3,
        }
    )
    result = evaluate_vard_hypotheses(
        records,
        resamples=40,
        block_lengths=(1,),
        seed=7,
        min_months=1,
        min_candidates=1,
        min_accepted=1,
        min_years=1,
    )
    assert set(result) == {"H01", "H02", "H03", "H04", "H05"}
    assert result["H01"]["estimate"] == 0
    for hypothesis in ("H02", "H03", "H04"):
        assert result[hypothesis]["estimate"] is None
        assert result[hypothesis]["status"] == "inconclusive"
        assert result[hypothesis]["invalid_fraction"] == 1.0
    assert result["H05"]["status"] == "inconclusive"


@pytest.mark.requirement("SP-070")
def test_gaussian_calibration_uses_variances_and_down_probability():
    assert uncertainty_calibration is not None, "VARD calibration is not implemented"
    records = pd.DataFrame(
        {"prediction": [0.0], "actual": [0.0], "aleatoric": [0.75], "epistemic": [0.25]}
    )
    result = uncertainty_calibration(records)
    assert result["count"] == 1
    assert result["nll"] == pytest.approx(0.9189385332046727)
    assert result["brier"] == pytest.approx(0.25)
    assert result["coverage_50"] == 1.0
    assert result["crps"] == pytest.approx(0.23369497725510913)


@pytest.mark.requirement("SP-070")
def test_next_open_allocation_includes_cost_and_cash_dividend():
    assert causal_allocation_diagnostic is not None, (
        "VARD next-open accounting is not implemented"
    )
    dates = pd.to_datetime(["2020-01-31", "2020-02-03", "2020-02-28", "2020-03-02"])
    market = pd.DataFrame(
        {
            "Date": dates,
            "Open": [100.0, 100.0, 110.0, 110.0],
            "Dividends": [0.0, 0.0, 2.0, 0.0],
            "Stock Splits": [0.0] * 4,
        }
    )
    decisions = pd.DataFrame(
        {"decision_date": ["2020-01-31", "2020-02-28"], "accepted_D": [True, False]}
    )
    result = causal_allocation_diagnostic(market, decisions, variant="D")
    assert str(result.iloc[0]["execution_date"])[:10] == "2020-02-03"
    assert str(result.iloc[1]["execution_date"])[:10] == "2020-03-02"
    assert result.iloc[0]["target_weight"] == 0.6
    assert result.iloc[0]["transaction_cost"] > 0
    assert result.iloc[1]["dividend_cash"] > 0
    assert result.iloc[1]["target_weight"] == 1.0


@pytest.mark.requirement("SP-071")
def test_resume_is_same_execution_only_and_rejects_corruption(tmp_path):
    prices, manifest, root = study_case(tmp_path)
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    output = root / "resumable"
    first = run_vard_study(
        prices,
        manifest,
        output,
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="same-run",
        settings=settings,
        max_fits=1,
    )
    assert first["status"] == "incomplete" and first["trained_months"] == 1
    with pytest.raises(ValueError, match="fingerprint"):
        run_vard_study(
            prices,
            manifest,
            output,
            instrument="X",
            start="2020-01",
            end="2020-03",
            execution_id="different-run",
            settings=settings,
            resume=True,
        )
    checkpoints = sorted((output / "checkpoints").glob("month-*.json"))
    assert len(checkpoints) == 1
    checkpoints[0].write_text('{"invalid":true}')
    with pytest.raises(ValueError, match="checkpoint"):
        run_vard_study(
            prices,
            manifest,
            output,
            instrument="X",
            start="2020-01",
            end="2020-03",
            execution_id="same-run",
            settings=settings,
            resume=True,
        )


@pytest.mark.requirement("SP-071")
def test_resume_matches_fresh_execution_without_retraining_cached_fits(tmp_path):
    prices, manifest, root = study_case(tmp_path)
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    output = root / "resumable"
    run_vard_study(
        prices,
        manifest,
        output,
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="same-run",
        settings=settings,
        max_fits=1,
    )
    resumed = run_vard_study(
        prices,
        manifest,
        output,
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="same-run",
        settings=settings,
        resume=True,
    )
    fresh = run_vard_study(
        prices,
        manifest,
        root / "fresh",
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="fresh-run",
        settings=settings,
    )
    assert resumed["checkpoint_cache_hits"] == 1
    assert (
        resumed["trained_months"] + resumed["checkpoint_cache_hits"]
        == fresh["trained_months"]
    )
    assert resumed["canonical_hashes"] == fresh["canonical_hashes"]
    evidence = json.loads((output / "fit_evidence.json").read_text())
    assert len(evidence) == fresh["trained_months"]
    assert all(item["fit_performed"] is True for item in evidence)


@pytest.mark.requirement("SP-070", "SP-071")
def test_study_runner_emits_complete_separated_analyses(tmp_path):
    dates = pd.bdate_range("2018-01-01", "2020-05-07")
    close = 100 * np.exp(np.random.default_rng(19).normal(0, 0.01, len(dates)).cumsum())
    dividends = np.zeros(len(dates))
    dividends[np.flatnonzero(dates == pd.Timestamp("2020-02-14"))[0]] = 0.5
    prices = tmp_path / "prices.csv"
    pd.DataFrame(
        {
            "Date": dates.strftime("%Y-%m-%d"),
            "Open": close * 0.999,
            "Close": close,
            "Dividends": dividends,
            "Stock Splits": 0.0,
        }
    ).to_csv(prices, index=False)
    manifest = tmp_path / "snapshot.yaml"
    manifest.write_text(
        f"id: synthetic\nsource_id: synthetic\nsha256: {hashlib.sha256(prices.read_bytes()).hexdigest()}\n"
    )
    out = tmp_path / "study"
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    analysis = {
        "periods": {"sample": ["2020-01", "2020-03"]},
        "bootstrap_resamples": 30,
        "block_lengths": [1, 2],
        "random_control_draws": 20,
    }
    result = run_vard_study(
        prices,
        manifest,
        out,
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="analysis-run",
        settings=settings,
        analysis=analysis,
    )
    expected = {
        "predictions.csv",
        "outcomes.csv",
        "selections.csv",
        "hypotheses.json",
        "prediction_metrics.json",
        "calibration.json",
        "volatility_control.json",
        "economic_value.json",
        "random_controls.json",
        "canonical_hashes.json",
        "checksums.json",
    }
    assert all((out / name).is_file() for name in expected)
    assert "actual" not in pd.read_csv(out / "predictions.csv").columns
    selections = pd.read_csv(out / "selections.csv")
    assert set(selections["variant"]) == set("ABCD")
    assert (
        selections.groupby(["target_month", "threshold"])["prediction"]
        .nunique()
        .eq(1)
        .all()
    )
    hypotheses = json.loads((out / "hypotheses.json").read_text())["sample"]
    assert set(hypotheses) == {"H01", "H02", "H03", "H04", "H05"}
    for name, digest in json.loads((out / "checksums.json").read_text()).items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert result["canonical_hashes"] == json.loads(
        (out / "canonical_hashes.json").read_text()
    )


try:
    from selective_prediction.vard_study import paper_selection_diagnostics
except ImportError:
    paper_selection_diagnostics = None


@pytest.mark.requirement("SP-070")
def test_paper_conditional_selection_and_false_defense_decomposition():
    assert paper_selection_diagnostics is not None, (
        "VARD finite-sample diagnostics are not implemented"
    )
    rows = pd.DataFrame(
        {
            "target_month": ["2020-01", "2020-02", "2020-03", "2020-04", "2020-05"],
            "prediction": [-1.0] * 5,
            "actual": [-0.1, -0.2, -0.1, 0.1, 0.1],
            "accepted_A": [True] * 5,
            "accepted_B": [True, True, False, False, True],
            "accepted_C": [True, True, False, True, False],
            "accepted_D": [True, True, False, False, False],
        }
    )
    result = paper_selection_diagnostics(rows)
    assert result["conditional_selection"]["population"] == 5
    assert result["conditional_selection"]["population_hits"] == 3
    assert result["conditional_selection"]["selected"] == 2
    assert result["conditional_selection"]["selected_hits"] == 2
    assert result["conditional_selection"]["p_value"] == pytest.approx(0.3)
    assert result["false_defense_groups"] == {
        "B_only": 1,
        "C_only": 1,
        "both": 0,
        "neither": 0,
    }
    assert result["circular_shift"]["D"]["rotations"] == 4


@pytest.mark.requirement("SP-070")
def test_circular_shift_refuses_to_compress_missing_calendar_months():
    assert paper_selection_diagnostics is not None
    rows = pd.DataFrame(
        {
            "target_month": ["2020-01", "2020-02", "2020-03"],
            "prediction": [-1.0, -1.0, -1.0],
            "actual": [-0.1, np.nan, 0.1],
            "accepted_A": [True] * 3,
            "accepted_B": [True] * 3,
            "accepted_C": [True] * 3,
            "accepted_D": [True] * 3,
        }
    )
    result = paper_selection_diagnostics(rows)
    assert result["circular_shift"]["A"]["p_value"] is None
    assert result["circular_shift"]["A"]["reason"] == "missing_monthly_outcome"


@pytest.mark.requirement("SP-069")
def test_vard_future_perturbation_and_prior_rank_ties(tmp_path):
    from selective_prediction.vard import rank

    assert rank([0.1, 0.2, 0.2, 0.4], 0.2, 4) == pytest.approx(0.75)
    assert np.isnan(rank([0.1, 0.2], 0.2, 4))

    dates = pd.bdate_range("2018-01-01", "2020-06-05")
    base_close = 100 * np.exp(
        np.random.default_rng(10).normal(0, 0.01, len(dates)).cumsum()
    )
    perturbed = base_close.copy()
    cutoff = pd.Timestamp("2020-02-28")
    perturbed[dates > cutoff] *= 1.5

    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    results = []
    for label, values in (("base", base_close), ("perturbed", perturbed)):
        prices = tmp_path / f"{label}.csv"
        pd.DataFrame({"Date": dates.strftime("%Y-%m-%d"), "Close": values}).to_csv(
            prices, index=False
        )
        manifest = tmp_path / f"{label}.yaml"
        digest = hashlib.sha256(prices.read_bytes()).hexdigest()
        manifest.write_text(f"id: syn\nsource_id: syn\nsha256: {digest}\n")
        out = tmp_path / label
        run_vard_study(
            prices,
            manifest,
            out,
            instrument="X",
            start="2020-01",
            end="2020-03",
            execution_id=label,
            settings=settings,
        )
        results.append(pd.read_csv(out / "predictions.csv"))

    for col in (
        "prediction",
        "aleatoric",
        "epistemic",
        "aleatoric_rank",
        "epistemic_rank",
    ):
        pd.testing.assert_series_equal(
            results[0].loc[results[0]["target_month"] <= "2020-03", col],
            results[1].loc[results[1]["target_month"] <= "2020-03", col],
        )


@pytest.mark.requirement("SP-070")
def test_evaluate_hypotheses_rejects_inconsistent_ablation_intersection():
    records = pd.DataFrame(
        {
            "target_month": ["2020-01", "2020-02", "2020-03"],
            "prediction": [-0.1, -0.2, -0.3],
            "actual": [-0.1, 0.1, -0.2],
            "accepted_A": [True, True, True],
            "accepted_B": [True, True, False],
            "accepted_C": [True, False, True],
            "accepted_D": [False, False, False],
        }
    )
    with pytest.raises(ValueError, match="inconsistent"):
        evaluate_vard_hypotheses(records, resamples=10, block_lengths=(1,), seed=7)


@pytest.mark.requirement("SP-071")
def test_vard_study_parallel_workers_match_single_worker(tmp_path):
    prices, manifest, root = study_case(tmp_path)
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    single = run_vard_study(
        prices,
        manifest,
        root / "single",
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="single-run",
        settings=settings,
        workers=1,
    )
    parallel = run_vard_study(
        prices,
        manifest,
        root / "parallel",
        instrument="X",
        start="2020-01",
        end="2020-03",
        execution_id="parallel-run",
        settings=settings,
        workers=2,
    )
    assert single["canonical_hashes"] == parallel["canonical_hashes"]
    assert single["trained_months"] == parallel["trained_months"]
    assert single["checkpoint_cache_hits"] == parallel["checkpoint_cache_hits"] == 0


@pytest.mark.requirement("SP-071")
def test_vard_study_cli_runs_end_to_end(tmp_path, monkeypatch, capsys):
    from selective_prediction import cli

    prices, manifest, root = study_case(tmp_path)
    out = root / "cli-out"
    monkeypatch.setattr(
        "sys.argv",
        [
            "selective-prediction",
            "vard-study",
            "--prices",
            str(prices),
            "--manifest",
            str(manifest),
            "--instrument",
            "X",
            "--start-month",
            "2020-01",
            "--end-month",
            "2020-03",
            "--execution-id",
            "cli-run-1",
            "--iterations",
            "12",
            "--ensembles",
            "2",
            "--rank-window",
            "2",
            "--min-train-rows",
            "252",
            "--output",
            str(out),
        ],
    )
    cli.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "complete"
    assert summary["execution_id"] == "cli-run-1"
    assert (out / "predictions.csv").is_file()
    assert (out / "outcomes.csv").is_file()
