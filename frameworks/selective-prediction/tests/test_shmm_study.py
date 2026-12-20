"""Specification, formula, causality, and BDD tests for SP-067/SP-068 sHMM study."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.cli import main as cli_main
from selective_prediction.hidden_markov import (
    CategoricalHMM,
    expand_heavy_state,
    reestimate_refining_hmm,
)
from selective_prediction.shmm import ShmmSettings

try:
    from selective_prediction.shmm_study import (
        DEFAULT_BLOCK_LENGTHS,
        DEFAULT_COVERAGE_BOUNDS,
        analyze_cross_fold_state_stability,
        compute_shmm_random_controls,
        evaluate_next_direction_h05,
        evaluate_shmm_hypotheses,
        evaluate_state_risk_h04,
        predict_next_direction_probs,
        run_shmm_study,
        shmm_shared_fit_stream,
    )
except ImportError:  # pragma: no cover - expected during VER-020 Red stage
    DEFAULT_BLOCK_LENGTHS = (10, 20, 50, 60)
    DEFAULT_COVERAGE_BOUNDS = tuple(round(0.1 * i, 1) for i in range(1, 11))
    shmm_shared_fit_stream = None
    evaluate_state_risk_h04 = None
    evaluate_next_direction_h05 = None
    predict_next_direction_probs = None
    evaluate_shmm_hypotheses = None
    analyze_cross_fold_state_stability = None
    compute_shmm_random_controls = None
    run_shmm_study = None


def _require_shmm_study():
    assert shmm_shared_fit_stream is not None, (
        "selective_prediction.shmm_study is not implemented"
    )


def _synthetic_prices(periods: int = 160, seed: int = 2026) -> pd.Series:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2018-01-01", periods=periods)
    rets = rng.normal(0.0005, 0.01, size=periods - 1)
    # Inject a deterministic flat return to verify zero-return non-negative rule
    rets[5] = 0.0
    prices = np.empty(periods, dtype=float)
    prices[0] = 100.0
    prices[1:] = 100.0 * np.cumprod(1.0 + rets)
    return pd.Series(prices, index=dates, name="Close")


def _small_settings() -> ShmmSettings:
    return ShmmSettings(
        training_window=60,
        test_window=20,
        hidden_states=3,
        observation_length=3,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=4,
        restarts=2,
        max_iter=5,
        rr_visit_bound=0.4,
        rr_max_refinements=10,
        rr_approximation_depth=1,
        seed=2011,
    )


def _write_verified_snapshot(
    tmp_path: Path, close: pd.Series, member: str = "etfs/SPY.csv"
):
    csv_path = tmp_path / "files" / member
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(
        {
            "Date": [d.strftime("%Y-%m-%d") for d in close.index],
            "Open": close.to_numpy(),
            "High": close.to_numpy(),
            "Low": close.to_numpy(),
            "Close": close.to_numpy(),
            "Adj Close": close.to_numpy(),
            "Volume": 1000,
            "Dividends": 0.0,
            "Stock Splits": 0.0,
        }
    )
    df.to_csv(csv_path, index=False)
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    members = [{"path": member, "sha256": digest}]
    manifest_sha = hashlib.sha256(
        json.dumps(
            members, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()
    manifest_path = tmp_path / "snapshot.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "id: synthetic-test-snapshot",
                "dataset_version: '1.0'",
                "source_id: synthetic",
                "acquired_at: '2026-12-20T00:00:00+00:00'",
                "coverage:",
                f"  start: '{close.index[0].strftime('%Y-%m-%d')}'",
                f"  end: '{close.index[-1].strftime('%Y-%m-%d')}'",
                f"sha256: {manifest_sha}",
                "hash_scope: manifest",
                "validation:",
                "  integrity: passed",
                "  point_in_time: unverified",
                "members:",
                f"- path: {member}",
                f"  sha256: {digest}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return csv_path, manifest_path


# ---------------------------------------------------------------------------
# BDD Scenarios
# ---------------------------------------------------------------------------


@scenario(
    "../features/shmm-study.feature",
    "Shared-fit sHMM stream across coverage bounds 0.1 through 1.0 with accept-all-valid baseline and no future leakage",
)
def test_shared_fit_stream_scenario():
    pass


@given(
    "a synthetic daily price series spanning training and multiple walk-forward folds",
    target_fixture="bdd_prices",
)
def bdd_prices():
    return _synthetic_prices(140, seed=101)


@when(
    "shmm_shared_fit_stream runs with coverage bounds 0.1 through 1.0 and a fixed seed",
    target_fixture="bdd_stream",
)
def bdd_stream(bdd_prices):
    _require_shmm_study()
    settings = _small_settings()
    start = bdd_prices.index[1].strftime("%Y-%m-%d")
    end = bdd_prices.index[-1].strftime("%Y-%m-%d")
    base = shmm_shared_fit_stream(
        bdd_prices,
        "SYNTH",
        start,
        end,
        settings,
        coverage_bounds=DEFAULT_COVERAGE_BOUNDS,
    )
    perturbed = bdd_prices.copy()
    # Perturb prices strictly after the first fold (training 60 + test 20 = 80 returns -> index 81+)
    perturbed.iloc[81:] = perturbed.iloc[81:] * 1.37
    pert = shmm_shared_fit_stream(
        perturbed,
        "SYNTH",
        start,
        end,
        settings,
        coverage_bounds=DEFAULT_COVERAGE_BOUNDS,
    )
    return base, pert


@then(
    "naive and rli share identical root HMM predictions, state risks, and visit rates per fold"
)
def check_naive_rli_share_root(bdd_stream):
    base, _ = bdd_stream
    preds = base["predictions"]
    naive = (
        preds[preds["method"] == "naive"]
        .sort_values(["fold", "target_end_date"])
        .reset_index(drop=True)
    )
    rli = (
        preds[preds["method"] == "rli"]
        .sort_values(["fold", "target_end_date"])
        .reset_index(drop=True)
    )
    assert len(naive) > 0
    pd.testing.assert_series_equal(
        naive["prediction"], rli["prediction"], check_names=False
    )
    np.testing.assert_allclose(naive["state_risk"], rli["state_risk"], equal_nan=True)
    np.testing.assert_allclose(
        naive["state_visit_rate"], rli["state_visit_rate"], equal_nan=True
    )


@then(
    "coverage bound 1.0 includes an explicit accept_all_valid policy distinct from rejection_bound 0.0"
)
def check_accept_all_valid_policy(bdd_stream):
    base, _ = bdd_stream
    decisions = base["policy_decisions"]
    policies = set(decisions["policy"].unique())
    assert "accept_all_valid" in policies
    assert "coverage_1.0" in policies
    acc_all = decisions[decisions["policy"] == "accept_all_valid"]
    valid_mask = acc_all["has_valid_direction"].to_numpy(dtype=bool)
    assert (acc_all.loc[valid_mask, "accepted"].to_numpy(dtype=bool)).all()
    assert not (acc_all.loc[~valid_mask, "accepted"].to_numpy(dtype=bool)).any()


@then(
    "perturbing prices after the first fold end leaves first-fold predictions, H04 risks, and H05 probabilities unchanged"
)
def check_fold0_causality(bdd_stream):
    base, pert = bdd_stream
    b0 = (
        base["predictions"][base["predictions"]["fold"] == 0]
        .sort_values(["method", "target_end_date"])
        .reset_index(drop=True)
    )
    p0 = (
        pert["predictions"][pert["predictions"]["fold"] == 0]
        .sort_values(["method", "target_end_date"])
        .reset_index(drop=True)
    )
    pd.testing.assert_frame_equal(b0, p0)

    bh0 = (
        base["h05_records"][base["h05_records"]["fold"] == 0]
        .sort_values("target_end_date")
        .reset_index(drop=True)
    )
    ph0 = (
        pert["h05_records"][pert["h05_records"]["fold"] == 0]
        .sort_values("target_end_date")
        .reset_index(drop=True)
    )
    np.testing.assert_allclose(bh0["p_up_hmm"], ph0["p_up_hmm"], equal_nan=True)
    np.testing.assert_allclose(bh0["p_up_markov"], ph0["p_up_markov"], equal_nan=True)


@scenario(
    "../features/shmm-study.feature",
    "H04 State Risk, H05 observable next-direction log loss, and five-hypothesis Bonferroni bootstrap evaluation",
)
def test_h04_h05_bootstrap_scenario():
    pass


@given(
    "a shared-fit sHMM prediction stream and fold state diagnostics across walk-forward folds",
    target_fixture="bdd_eval_input",
)
def bdd_eval_input():
    _require_shmm_study()
    prices = _synthetic_prices(140, seed=202)
    settings = _small_settings()
    return shmm_shared_fit_stream(
        prices,
        "SYNTH",
        prices.index[1].strftime("%Y-%m-%d"),
        prices.index[-1].strftime("%Y-%m-%d"),
        settings,
        coverage_bounds=DEFAULT_COVERAGE_BOUNDS,
    )


@when(
    "H04 State Risk, H05 observable next-direction log loss, matched random controls, and five-hypothesis bootstrap execute",
    target_fixture="bdd_eval_out",
)
def bdd_eval_out(bdd_eval_input):
    h04 = evaluate_state_risk_h04(bdd_eval_input["h04_records"])
    h05 = evaluate_next_direction_h05(bdd_eval_input["h05_records"])
    hyp = evaluate_shmm_hypotheses(
        bdd_eval_input["predictions"],
        bdd_eval_input["policy_decisions"],
        bdd_eval_input["h04_records"],
        bdd_eval_input["h05_records"],
        bootstrap_resamples=200,
        block_lengths=DEFAULT_BLOCK_LENGTHS,
        primary_block_length=20,
        seed=20261220,
    )
    return h04, h05, hyp


@then(
    "H04 reports posterior-weighted and hard-assignment Brier loss improvement, BSS, AUROC, and calibration without test calibration"
)
def check_h04_outputs(bdd_eval_out):
    h04, _, _ = bdd_eval_out
    for mode in ("posterior_weighted", "hard_assignment"):
        block = h04["root"][mode]
        for key in (
            "brier_state",
            "brier_baseline",
            "brier_improvement",
            "bss",
            "auroc",
            "ece",
            "calibration_bins",
        ):
            assert key in block


@then(
    "H05 reports causal overlap-compatible next-direction log loss against first-order Markov and Bernoulli baselines"
)
def check_h05_outputs(bdd_eval_out):
    _, h05, _ = bdd_eval_out
    for key in (
        "hmm_log_loss",
        "markov_log_loss",
        "bernoulli_log_loss",
        "log_loss_improvement",
        "relative_improvement",
    ):
        assert key in h05


@then(
    "H01 through H05 report 95% CIs, Bonferroni 99% CIs, sensitivity block lengths 10, 20, 50, and 60, and explicit verdicts"
)
def check_h01_h05_outputs(bdd_eval_out):
    _, _, hyp = bdd_eval_out
    assert set(hyp["sensitivity_block_lengths"].keys()) == {"10", "20", "50", "60"}
    valid_verdicts = {"supported", "no_positive_evidence", "inconclusive", "blocked"}
    for hid in ("H01", "H02", "H03", "H04", "H05"):
        h = hyp["hypotheses"][hid]
        assert "ci_95" in h
        assert "ci_99_bonferroni" in h
        assert h["verdict"] in valid_verdicts


@scenario(
    "../features/shmm-study.feature",
    "End-to-end sHMM study runner separates decisions from outcomes and records paper-vs-implementation provenance",
)
def test_runner_scenario(tmp_path):
    pass


@given(
    "a byte-verified Snapshot CSV spanning warmup, Research, and Historical OOS windows",
    target_fixture="bdd_snapshot",
)
def bdd_snapshot(tmp_path):
    prices = _synthetic_prices(160, seed=303)
    csv_path, manifest_path = _write_verified_snapshot(tmp_path, prices)
    return prices, csv_path, manifest_path, tmp_path / "out"


@when(
    "run_shmm_study executes continuously across the fixed fold alignment",
    target_fixture="bdd_run_result",
)
def bdd_run_result(bdd_snapshot):
    _require_shmm_study()
    prices, csv_path, manifest_path, out_dir = bdd_snapshot
    dates = prices.index
    return run_shmm_study(
        prices_path=csv_path,
        manifest_path=manifest_path,
        member="etfs/SPY.csv",
        instrument="SPY",
        study_mode="spy_validation",
        sample_start=dates[1].strftime("%Y-%m-%d"),
        research_start=dates[61].strftime("%Y-%m-%d"),
        research_end=dates[100].strftime("%Y-%m-%d"),
        oos_start=dates[101].strftime("%Y-%m-%d"),
        end=dates[-1].strftime("%Y-%m-%d"),
        settings=_small_settings(),
        bootstrap_resamples=100,
        output_dir=out_dir,
    )


@then(
    "decision-only predictions.csv and separate outcomes.csv are emitted without leaking future labels"
)
def check_decision_outcome_separation(bdd_snapshot):
    _, _, _, out_dir = bdd_snapshot
    preds = pd.read_csv(out_dir / "predictions.csv")
    outcomes = pd.read_csv(out_dir / "outcomes.csv")
    for forbidden in (
        "actual",
        "actual_direction",
        "realized_return",
        "realized_direction",
        "correct",
    ):
        assert forbidden not in preds.columns
    assert "prediction_id" in preds.columns
    assert "prediction_id" in outcomes.columns
    assert len(preds) == len(outcomes)


@then(
    "risk_coverage_metrics.csv, common_coverage_comparison.csv, fold_diagnostics.csv, h04_state_risk.json, h05_market_state.json, state_stability.json, hypotheses.json, run.json, and checksums.json are verified"
)
def check_runner_artifacts(bdd_snapshot):
    _, _, _, out_dir = bdd_snapshot
    expected = (
        "predictions.csv",
        "outcomes.csv",
        "risk_coverage_metrics.csv",
        "common_coverage_comparison.csv",
        "fold_diagnostics.csv",
        "h04_state_risk.json",
        "h05_market_state.json",
        "state_stability.json",
        "hypotheses.json",
        "run.json",
        "checksums.json",
    )
    checksums = json.loads((out_dir / "checksums.json").read_text(encoding="utf-8"))
    for name in expected:
        assert (out_dir / name).is_file(), f"Missing output {name}"
        if name != "checksums.json":
            actual_sha = hashlib.sha256((out_dir / name).read_bytes()).hexdigest()
            assert checksums["files"][name] == actual_sha


@then(
    "run.json discloses implementation-specific parameters, B2-1A blocked status, PIT unverified status, and non-prospective Historical OOS semantics"
)
def check_run_json_disclosures(bdd_snapshot):
    _, _, _, out_dir = bdd_snapshot
    run = json.loads((out_dir / "run.json").read_text(encoding="utf-8"))
    assert "implementation_specific_parameters" in run
    assert run["b2_1a_status"] == "blocked"
    assert run["point_in_time_status"] == "unverified"
    assert run["historical_oos_is_prospective"] is False


# ---------------------------------------------------------------------------
# Focused Hand-Calculation & Edge-Case Tests
# ---------------------------------------------------------------------------


def test_rr_eq_3_2_hand_calculation():
    """Verify Algorithm 1 / Eq. (3.2) constrained updates against hand calculation."""
    parent = CategoricalHMM(
        initial=np.array([0.6, 0.4]),
        transition=np.array([[0.7, 0.3], [0.2, 0.8]]),
        emission=np.array([[0.8, 0.2], [0.3, 0.7]]),
    )
    child = CategoricalHMM(
        initial=np.array([0.4, 0.6]),
        transition=np.array([[0.5, 0.5], [0.25, 0.75]]),
        emission=np.array([[0.9, 0.1], [0.1, 0.9]]),
    )
    expanded, child_states = expand_heavy_state(parent, 0, child)
    gamma = np.array(
        [
            [0.2, 0.5, 0.3],
            [0.4, 0.2, 0.4],
            [0.1, 0.6, 0.3],
        ]
    )
    xi = np.array(
        [
            [[0.1, 0.05, 0.05], [0.15, 0.2, 0.15], [0.15, 0.05, 0.1]],
            [[0.05, 0.25, 0.1], [0.02, 0.13, 0.05], [0.03, 0.22, 0.15]],
        ]
    )
    obs = np.array([0, 1, 0], dtype=np.int64)
    updated = reestimate_refining_hmm(parent, 0, expanded, gamma, xi, obs, child_states)
    pi_exp = np.array([0.64, 0.36])
    a_exp = np.array([[0.33 / 0.53, 0.20 / 0.53], [0.27 / 0.52, 0.25 / 0.52]])
    b_exp = np.array([[1.1 / 1.3, 0.2 / 1.3], [0.6 / 1.0, 0.4 / 1.0]])
    np.testing.assert_allclose(
        updated.initial[list(child_states)], parent.initial[0] * pi_exp
    )
    np.testing.assert_allclose(
        updated.transition[np.ix_(child_states, child_states)],
        parent.transition[0, 0] * a_exp,
    )
    np.testing.assert_allclose(updated.emission[list(child_states)], b_exp)


@pytest.mark.requirement("SP-067")
def test_h05_overlap_compatible_next_direction_hand_calc():
    """Verify exact Bayes normalization over the two overlap-compatible next symbols."""
    _require_shmm_study()
    model = CategoricalHMM(
        initial=np.array([1.0, 0.0]),
        transition=np.array([[0.8, 0.2], [0.3, 0.7]]),
        # 8 symbols (context length 3)
        emission=np.array(
            [
                [0.05, 0.05, 0.05, 0.05, 0.10, 0.30, 0.20, 0.20],
                [0.25, 0.05, 0.05, 0.05, 0.10, 0.10, 0.30, 0.10],
            ]
        ),
    )
    # Filtered state alpha_t = [0.6, 0.4], last context o_t = (1, 1, 0) = 6
    # Overlap prefix (lower 2 bits) = (1, 0) = 2 -> compatible next symbols:
    # o^(0) = (2 << 1) | 0 = 4, o^(1) = (2 << 1) | 1 = 5
    alpha_t = np.array([[0.6, 0.4]])
    last_context = np.array([6], dtype=np.int64)
    p_up = predict_next_direction_probs(
        model, alpha_t, last_context, obs_length=3, smoothing=0.0
    )
    pi_next = alpha_t[0] @ model.transition  # [0.60, 0.40]
    q = pi_next @ model.emission
    expected = q[5] / (q[4] + q[5])
    assert p_up[0] == pytest.approx(expected, rel=1e-12)


@pytest.mark.requirement("SP-067")
def test_h04_brier_bss_and_zero_denominator():
    _require_shmm_study()
    # Constant perfect baseline => brier_baseline == 0 => BSS must be None
    perfect = pd.DataFrame(
        {
            "method": ["root", "root"],
            "fold": [0, 0],
            "risk_pw": [0.0, 0.0],
            "baseline_pw": [0.0, 0.0],
            "risk_hard": [0.0, 0.0],
            "baseline_hard": [0.0, 0.0],
            "error": [0, 0],
            "error_hard": [0, 0],
            "state_id": [0, 1],
        }
    )
    out = evaluate_state_risk_h04(perfect)
    assert out["root"]["posterior_weighted"]["bss"] is None

    # Hand-checked nonzero case
    df = pd.DataFrame(
        {
            "method": ["root"] * 4,
            "fold": [0] * 4,
            "risk_pw": [0.2, 0.2, 0.8, 0.8],
            "baseline_pw": [0.5] * 4,
            "risk_hard": [0.2, 0.2, 0.8, 0.8],
            "baseline_hard": [0.5] * 4,
            "error": [0, 0, 1, 1],
            "error_hard": [0, 0, 1, 1],
            "state_id": [0, 0, 1, 1],
        }
    )
    res = evaluate_state_risk_h04(df)["root"]["posterior_weighted"]
    assert res["brier_state"] == pytest.approx(0.04)
    assert res["brier_baseline"] == pytest.approx(0.25)
    assert res["brier_improvement"] == pytest.approx(0.21)
    assert res["bss"] == pytest.approx(1.0 - 0.04 / 0.25)
    assert res["auroc"] == pytest.approx(1.0)


@pytest.mark.requirement("SP-067")
def test_cross_fold_state_stability_and_permutation_null():
    _require_shmm_study()
    rng = np.random.default_rng(7)
    folds = []
    for f in range(4):
        model = CategoricalHMM(
            initial=np.ones(3) / 3,
            transition=np.array([[0.7, 0.2, 0.1], [0.1, 0.8, 0.1], [0.2, 0.2, 0.6]]),
            emission=rng.dirichlet(np.ones(8), size=3),
        )
        folds.append(
            {
                "fold": f,
                "train_start_idx": f * 50,
                "train_end_idx": f * 50 + 60,
                "model": model,
                "occupancy": np.array([0.4, 0.35, 0.25]),
                "state_returns_mean": np.array([0.001, 0.0, -0.001]),
                "state_returns_std": np.array([0.01, 0.008, 0.015]),
            }
        )
    stab = analyze_cross_fold_state_stability(folds, seed=20261220)
    assert "adjacent_fold_js_mean" in stab
    assert "non_overlapping_js_mean" in stab
    assert "permutation_null_js_mean" in stab
    assert len(stab["occupancy_summary"]) == 3


@pytest.mark.requirement("SP-067")
def test_random_controls_match_valid_pool_counts():
    _require_shmm_study()
    df = pd.DataFrame(
        {
            "fold": [0, 0, 0, 0, 1, 1, 1, 1],
            "prediction": [1, 1, 0, 0, 1, 0, 1, 0],
            "actual_direction": [1, 0, 0, 1, 1, 1, 0, 0],
            "has_valid_direction": [True] * 8,
            "accepted": [True, False, True, False, True, False, False, True],
        }
    )
    ctrl = compute_shmm_random_controls(df)
    assert ctrl["matched_total_accepted"] == 4
    assert ctrl["random_coverage_expected_risk"] is not None
    assert ctrl["random_direction_expected_risk"] is not None


@pytest.mark.requirement("SP-068")
def test_shmm_study_cli_parser_help(monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", ["selective-prediction", "shmm-study", "--help"])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 0


@scenario(
    "../features/shmm-study.feature",
    "Safe JSON checkpoint integrity rejects mismatched or corrupted checkpoints and matches fresh multi-worker runs",
)
def test_checkpoint_integrity_and_canonical_invariance_scenario(tmp_path):
    pass


@given(
    "a byte-verified Snapshot CSV and a small deterministic sHMM configuration",
    target_fixture="ckpt_bdd_input",
)
def ckpt_bdd_input(tmp_path):
    prices = _synthetic_prices(140, seed=404)
    csv_path, manifest_path = _write_verified_snapshot(tmp_path, prices)
    return prices, csv_path, manifest_path, tmp_path


@when(
    "run_shmm_study executes with workers=1, workers=2, and safe JSON checkpoint resume",
    target_fixture="ckpt_bdd_runs",
)
def ckpt_bdd_runs(ckpt_bdd_input):
    prices, csv_path, manifest_path, tmp_path = ckpt_bdd_input
    dates = prices.index
    kwargs = {
        "prices_path": csv_path,
        "manifest_path": manifest_path,
        "member": "etfs/SPY.csv",
        "instrument": "SPY",
        "study_mode": "spy_validation",
        "sample_start": dates[1].strftime("%Y-%m-%d"),
        "research_start": dates[61].strftime("%Y-%m-%d"),
        "research_end": dates[100].strftime("%Y-%m-%d"),
        "oos_start": dates[101].strftime("%Y-%m-%d"),
        "end": dates[-1].strftime("%Y-%m-%d"),
        "settings": _small_settings(),
        "bootstrap_resamples": 100,
    }
    ckpt_dir = tmp_path / "ckpt_json"
    out_w1 = tmp_path / "out_w1"
    out_w2 = tmp_path / "out_w2"
    out_res = tmp_path / "out_res"
    run_shmm_study(**kwargs, workers=1, checkpoint_dir=None, output_dir=out_w1)
    run_shmm_study(**kwargs, workers=2, checkpoint_dir=ckpt_dir, output_dir=out_w2)
    run_shmm_study(**kwargs, workers=2, checkpoint_dir=ckpt_dir, output_dir=out_res)
    return out_w1, out_w2, out_res, ckpt_dir, kwargs, tmp_path


@then(
    "single-worker, multi-worker, and resumed runs produce identical canonical_hashes.json digests"
)
def check_canonical_hashes_match(ckpt_bdd_runs):
    out_w1, out_w2, out_res, _, _, _ = ckpt_bdd_runs
    for d in (out_w1, out_w2, out_res):
        assert (d / "canonical_hashes.json").is_file()
    h1 = json.loads((out_w1 / "canonical_hashes.json").read_text(encoding="utf-8"))
    h2 = json.loads((out_w2 / "canonical_hashes.json").read_text(encoding="utf-8"))
    h3 = json.loads((out_res / "canonical_hashes.json").read_text(encoding="utf-8"))
    assert h1["canonical_results_sha256"] == h2["canonical_results_sha256"]
    assert h1["canonical_results_sha256"] == h3["canonical_results_sha256"]


@then(
    "run.json separates execution_metadata including trained_folds and checkpoint_cache_hits"
)
def check_execution_metadata_separated(ckpt_bdd_runs):
    out_w1, out_w2, out_res, ckpt_dir, _, _ = ckpt_bdd_runs
    r1 = json.loads((out_w1 / "run.json").read_text(encoding="utf-8"))
    r2 = json.loads((out_w2 / "run.json").read_text(encoding="utf-8"))
    r3 = json.loads((out_res / "run.json").read_text(encoding="utf-8"))
    assert r1["execution_metadata"]["checkpoint_cache_hits"] == 0
    assert r1["execution_metadata"]["trained_folds"] > 0
    assert r2["execution_metadata"]["checkpoint_cache_hits"] == 0
    assert r2["execution_metadata"]["workers"] == 2
    assert r3["execution_metadata"]["checkpoint_cache_hits"] == r1["total_folds"]
    assert r3["execution_metadata"]["trained_folds"] == 0
    assert list(ckpt_dir.glob("*.json"))
    assert not list(ckpt_dir.glob("*.pkl"))


@then("corrupted or parameter-mismatched JSON checkpoints are explicitly rejected")
def check_bad_checkpoints_rejected(ckpt_bdd_runs):
    _, _, _, ckpt_dir, kwargs, tmp_path = ckpt_bdd_runs
    # 1. Parameter mismatch must be rejected
    alt_settings = ShmmSettings(
        training_window=60,
        test_window=20,
        hidden_states=3,
        observation_length=3,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=4,
        restarts=2,
        max_iter=5,
        rr_visit_bound=0.4,
        rr_max_refinements=10,
        rr_approximation_depth=1,
        seed=9999,
    )
    alt_kwargs = dict(kwargs)
    alt_kwargs["settings"] = alt_settings
    with pytest.raises(ValueError, match="fingerprint|mismatch|incompatible"):
        run_shmm_study(
            **alt_kwargs,
            workers=1,
            checkpoint_dir=ckpt_dir,
            output_dir=tmp_path / "out_mismatch",
        )
    # 2. Corrupted JSON checkpoint must be rejected
    bad_ckpt = tmp_path / "ckpt_corrupt"
    bad_ckpt.mkdir(parents=True, exist_ok=True)
    first_json = min(ckpt_dir.glob("fold-*.json"))
    (bad_ckpt / first_json.name).write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="(?i)corrupt|invalid|integrity"):
        run_shmm_study(
            **kwargs,
            workers=1,
            checkpoint_dir=bad_ckpt,
            output_dir=tmp_path / "out_corrupt",
        )


@pytest.mark.requirement("SP-067")
def test_hungarian_js_distance_clamps_near_identical_rows():
    from scipy.spatial.distance import jensenshannon
    from selective_prediction.shmm_study import _hungarian_js_distance

    # Actual SPY fold-00011[2] vs fold-00052[2] root HMM emission rows that
    # trigger a NaN from scipy.spatial.distance.jensenshannon after 1e-12
    # clipping and normalization (max_abs_diff = 3.274e-25).
    em_a = np.array(
        [
            [
                1.47596432695947e-47,
                1.2899431238916226e-109,
                1.2617401715455456e-83,
                2.765496774098581e-110,
                3.278588445310192e-13,
                5.891231317028939e-77,
                0.9999999999996727,
                1.8317590609501017e-29,
            ]
        ],
        dtype=float,
    )
    em_b = np.array(
        [
            [
                4.025034272475125e-127,
                1.616862760257081e-224,
                6.34293101568386e-26,
                6.293124610354902e-102,
                1.612073657001897e-82,
                1.3705889923139222e-182,
                1.0,
                7.017260727086534e-18,
            ]
        ],
        dtype=float,
    )

    pa = np.clip(em_a[0], 1e-12, None)
    pa /= pa.sum()
    pb = np.clip(em_b[0], 1e-12, None)
    pb /= pb.sum()
    with np.errstate(invalid="ignore"):
        raw_js = float(jensenshannon(pa, pb, base=2.0))
    assert np.isnan(raw_js)

    d = _hungarian_js_distance(em_a, em_b)
    assert np.isfinite(d)
    assert d == pytest.approx(0.0, abs=1e-12)
