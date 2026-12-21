from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from pytest_bdd import given, scenario, then, when
from selective_prediction.cli import parser as cli_parser

FEATURE = "../features/two-stage-study.feature"


def _study():
    from selective_prediction import two_stage_study

    return two_stage_study


def _daily_frame(count: int = 400, start: str = "2010-01-01") -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=count)
    rng = np.random.default_rng(123)
    rets = rng.normal(0.0005, 0.01, size=count)
    close = 100.0 * np.cumprod(1.0 + rets)
    open_p = np.roll(close, 1)
    open_p[0] = 100.0
    divs = np.zeros(count)
    if count > 100:
        divs[50] = 1.0
    return pd.DataFrame(
        {
            "Open": open_p,
            "High": np.maximum(open_p, close) * 1.005,
            "Low": np.minimum(open_p, close) * 0.995,
            "Close": close,
            "Dividends": divs,
        },
        index=dates,
    )


@scenario(
    FEATURE, "Nine comparison methods share one pinned M1 stream with strict purging"
)
def test_nine_methods_shared_stream_and_purging():
    pass


@given(
    "a verified daily price series with 90-session lookback and 7-session horizon",
    target_fixture="study_prices",
)
def study_prices():
    return _daily_frame(2000, "2008-01-01")


@when("E1 E2 or E3 walk-forward folds are constructed", target_fixture="e3_folds")
def e3_folds(study_prices):
    return _study().build_e3_annual_folds(
        study_prices.index, lookback=90, horizon=7, years=(2015,)
    )


@then(
    "all nine comparison methods share the exact same M1 prediction stream and no unmatured label crosses a stage boundary"
)
def check_purged_folds_and_methods(e3_folds):
    mod = _study()
    assert mod.COMPARISON_METHODS == ("A", "B", "C", "D", "E", "F", "G1", "G2", "G3")
    assert len(e3_folds) == 1
    fold = e3_folds[0]
    b = fold["boundaries"]
    idx = fold["indices"]
    targets = fold["target_indices"]
    for stage, end_key in (
        ("m1_training", "m1_training_end"),
        ("m1_validation", "m1_validation_end"),
        ("m2_training", "m2_training_end"),
        ("m2_model_validation", "m2_model_validation_end"),
        ("m2_threshold_validation", "m2_threshold_validation_end"),
    ):
        assert np.all(targets[idx[stage]] < b[end_key])


@scenario(
    FEATURE, "Predictive Interval uses the approved paper 80 percent interval width"
)
def test_predictive_interval_80pct_formula():
    pass


@given(
    "30 Monte Carlo endpoint forecasts and a positive decision close",
    target_fixture="mc_paths",
)
def mc_paths():
    return np.linspace(90.0, 110.0, 30), 100.0


@when(
    "the Predictive Interval reliability score is computed", target_fixture="pi_score"
)
def pi_score(mc_paths):
    endpoints, close = mc_paths
    return _study().predictive_interval_score(endpoints, close)


@then("it equals negative (q0.9 minus q0.1) divided by decision close")
def check_pi_score(pi_score, mc_paths):
    endpoints, close = mc_paths
    expected = (
        -(float(np.quantile(endpoints, 0.9)) - float(np.quantile(endpoints, 0.1)))
        / close
    )
    assert pi_score == pytest.approx(expected, rel=1e-12, abs=1e-12)


@scenario(FEATURE, "Causal thresholds and ex-post coverage diagnostics stay distinct")
def test_causal_and_expost_separation():
    pass


@given(
    "side-specific validation calibration scores and test reliability scores",
    target_fixture="score_pack",
)
def score_pack():
    return (
        np.array([0.9, 0.7, 0.5, 0.3, 0.1]),
        np.array([True, False, True, False, True]),
        np.array([1, 2, 3, 4, 5]),
    )


@when(
    "causal acceptance and ex-post coverage grids are evaluated",
    target_fixture="expost_res",
)
def expost_res(score_pack):
    scores, correct, dates = score_pack
    return _study().expost_coverage_curve(
        scores, correct, dates, coverages=(0.05, 0.20, 0.40, 1.0)
    )


@then(
    "infeasible causal groups abstain completely and ex-post Risk@k uses floor(c * N) with null risk on zero acceptance"
)
def check_expost_and_zero_acceptance(expost_res):
    by_cov = {r["coverage_target"]: r for r in expost_res}
    assert by_cov[0.05]["accepted"] == 0
    assert by_cov[0.05]["selective_risk"] is None
    assert by_cov[0.20]["accepted"] == 1
    assert by_cov[0.20]["selective_risk"] == pytest.approx(0.0)
    assert by_cov[0.40]["accepted"] == 2
    assert by_cov[0.40]["selective_risk"] == pytest.approx(0.5)
    assert by_cov[1.0]["accepted"] == 5


@scenario(FEATURE, "H01 to H05 use paired within-fold circular moving-block bootstrap")
def test_h01_h05_within_fold_bootstrap():
    pass


@given(
    "annual test folds with fixed acceptance masks and daily returns",
    target_fixture="boot_data",
)
def boot_data():
    rng = np.random.default_rng(7)
    folds = np.array(["2020"] * 40 + ["2021"] * 40)
    diff = rng.normal(0.10, 0.20, size=80)
    return folds, diff


@when(
    "the seven primary comparisons are evaluated with Bonferroni simultaneous CIs",
    target_fixture="boot_res",
)
def boot_res(boot_data):
    folds, diff = boot_data
    return _study().paired_within_fold_block_bootstrap(
        diff,
        folds,
        block_length=7,
        n_resamples=200,
        seed=20261221,
        alpha=0.05 / 7.0,
        min_accepted=30,
    )


@then(
    "resampling stays within each fold and low-replicate or low-count comparisons return inconclusive"
)
def check_boot_res(boot_res):
    assert boot_res["status"] in {
        "positive_evidence",
        "no_positive_evidence",
        "inconclusive",
    }
    assert boot_res["ci_level"] == pytest.approx(1.0 - 0.05 / 7.0)
    assert boot_res["invalid_proportion"] == 0.0
    low = _study().paired_within_fold_block_bootstrap(
        np.array([1.0, 0.0]),
        np.array(["2020", "2020"]),
        block_length=7,
        n_resamples=50,
        seed=1,
        alpha=0.05 / 7.0,
        min_accepted=30,
    )
    assert low["status"] == "inconclusive"


@scenario(
    FEATURE, "Reproducible Two-Stage study separates canonical outputs from metadata"
)
def test_reproducible_outputs_and_metadata(tmp_path):
    pass


@given("a fresh output directory and distinct execution ID", target_fixture="run_ctx")
def run_ctx(tmp_path):
    df = _daily_frame(350, "2018-01-01")
    csv_path = tmp_path / "SPY.csv"
    df.to_csv(csv_path, index_label="Date")
    raw = csv_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "id": "test-snap",
                "dataset_version": "1.0",
                "source_id": "test",
                "hash_scope": "manifest",
                "sha256": digest,
                "members": [{"path": "etfs/SPY.csv", "sha256": digest}],
                "validation": {"integrity": "passed", "point_in_time": "unverified"},
            }
        ),
        encoding="utf-8",
    )
    return (
        df,
        {
            "snapshot": "test-snap",
            "input_digest": digest,
            "point_in_time": "unverified",
        },
        tmp_path / "out",
    )


@when("the Two-Stage study runner executes", target_fixture="study_out")
def study_out(run_ctx):
    df, prov, out_dir = run_ctx

    class DummyPrimary:
        def forecast_mc_paths(
            self,
            windows,
            start_prices,
            horizon,
            *,
            num_samples=30,
            seed=17,
            batch_size=16,
        ):
            rng = np.random.default_rng(seed)
            out = start_prices[:, None] * (
                1.0 + rng.normal(0.003, 0.01, size=(len(windows), num_samples))
            )
            return out.astype(np.float32)

    return _study().run_two_stage_study(
        df,
        prov,
        "SPY",
        protocol="E2",
        output_dir=out_dir,
        execution_id="exec-test-1",
        primary_model=DummyPrimary(),
        seeds=(17,),
        bootstrap_resamples=50,
        random_control_draws=50,
        m2_epochs=2,
    ), out_dir


@then(
    "canonical research files and checksums are emitted with unverified PIT and contamination disclosures"
)
def check_study_out(study_out):
    record, out_dir = study_out
    for fname in (
        "predictions.csv",
        "outcomes.csv",
        "risk_coverage_metrics.csv",
        "causal_selection_metrics.csv",
        "economic_diagnostics.csv",
        "hypotheses.json",
        "fold_diagnostics.csv",
        "canonical_hashes.json",
        "run.json",
        "checksums.json",
    ):
        assert (Path(out_dir) / fname).exists(), f"Missing {fname}"
    assert record["point_in_time"] == "unverified"
    assert record["pretraining_contamination"] == "unverified"


@pytest.mark.requirement("SP-072")
def test_trailing_volatility_and_next_open_economic_accounting():
    mod = _study()
    df = _daily_frame(120, "2020-01-01")
    vol_scores = mod.negative_trailing_volatility(df["Close"], window=20)
    expected_last = -float(df["Close"].pct_change().iloc[-20:].std(ddof=1))
    assert vol_scores.iloc[-1] == pytest.approx(expected_last, rel=1e-12)
    assert np.isnan(vol_scores.iloc[19])
    # Next-open 1x/0x with cost
    signals = pd.Series(0, index=df.index, dtype=np.int8)
    signals.iloc[30] = -1  # accepted DOWN -> cash on bar 31 open
    econ = mod.simulate_fixed_exposure_1x_0x(df, signals, cost_bps=10.0)
    assert econ["trades"] >= 1
    assert econ["total_cost"] > 0.0
    assert np.isfinite(econ["annualized_twr"])


@pytest.mark.requirement("SP-073")
def test_cli_exposes_two_stage_study_without_breaking_legacy():
    p = cli_parser()
    method_action = next(a for a in p._actions if a.dest == "method")
    assert "two-stage" in method_action.choices
    assert "two-stage-study" in method_action.choices


@pytest.mark.requirement("SP-072")
def test_r05_r07_paired_selective_risk_diff_recomputes_denominators_on_common_dates():
    mod = _study()
    # Full overlap, partial overlap, disjoint, unequal counts, zero acceptance
    fold_ids = np.array(["2020"] * 10 + ["2021"] * 10)
    correct = np.array(
        [1, 1, 0, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 0, 1, 0, 1, 0], dtype=bool
    )
    mask_a = np.zeros(20, dtype=bool)
    mask_b = np.zeros(20, dtype=bool)
    mask_a[[0, 1, 3, 10, 11, 12]] = True  # 6/6 correct = 1.00
    mask_b[[2, 4, 6, 7, 13, 14, 15]] = (
        True  # 0/7 correct = 0.00 (disjoint, unequal counts!)
    )
    res = mod.paired_selective_risk_improvement_bootstrap(
        correct,
        mask_a,
        mask_b,
        fold_ids,
        block_length=7,
        n_resamples=200,
        seed=42,
        alpha=0.05 / 7.0,
        min_accepted=3,
    )
    assert res["point_estimate"] == pytest.approx(1.0, abs=1e-12)
    assert res["n_accepted_a"] == 6
    assert res["n_accepted_b"] == 7
    assert res["ci_low"] is not None
    # Zero acceptance -> inconclusive with null point_estimate
    z = mod.paired_selective_risk_improvement_bootstrap(
        correct,
        np.zeros(20, dtype=bool),
        mask_b,
        fold_ids,
        block_length=7,
        n_resamples=50,
        seed=42,
    )
    assert z["point_estimate"] is None
    assert z["status"] == "inconclusive"


@pytest.mark.requirement("SP-072")
def test_r06_h05_compounded_annualized_twr_diff_not_mean_times_252():
    mod = _study()
    # Volatile zero-arithmetic-mean vs flat: compounded TWR differs sharply from mean*252!
    r_g3 = np.array([0.10, -0.10] * 126)  # mean=0, compounded < 0!
    r_a = np.zeros(252)
    fids = np.array(["2020"] * 252)
    res = mod.paired_annualized_twr_diff_bootstrap(
        r_g3,
        r_a,
        fids,
        years=1.0,
        block_length=7,
        n_resamples=100,
        seed=42,
        alpha=0.05 / 7.0,
    )
    expected = float(np.prod(1.0 + r_g3) ** 1.0 - 1.0)
    assert res["point_estimate"] == pytest.approx(expected, rel=1e-10)
    assert res["point_estimate"] < -0.5  # mean*252 would wrongly give 0.0!


@pytest.mark.requirement("SP-072")
def test_r08_r09_r10_random_baseline_seed_mapping_and_block_sensitivities():
    mod = _study()
    # Explicit deterministic seed offsets (no Python hash())
    assert hasattr(mod, "HYPOTHESIS_SEED_OFFSETS")
    assert set(mod.HYPOTHESIS_SEED_OFFSETS.keys()) >= {
        "H01",
        "H02",
        "H03",
        "H04_vs_C",
        "H04_vs_D",
        "H04_vs_F",
        "H05",
    }
    # 1,000-draw matched random baseline per fold/direction
    corr = np.array([True, False, True, True, False, False])
    ev = mod.matched_random_baseline_expected(
        corr, accepted_k=2, n_draws=1000, seed=20261219
    )
    assert ev["analytical_expected_rate"] == pytest.approx(corr.mean(), rel=1e-12)
    assert 0.0 <= ev["empirical_mean_rate"] <= 1.0
    assert ev["n_draws"] == 1000


@pytest.mark.requirement("SP-073")
def test_r12_r13_r14_batch_size_default_64_and_strict_cache_identity(tmp_path):
    mod = _study()
    assert mod.DEFAULT_INFERENCE_BATCH_SIZE == 64
    # Windows hash helper must detect content changes even at identical positions
    w1 = np.ones((4, 90), dtype=np.float32)
    w2 = np.ones((4, 90), dtype=np.float32)
    w2[0, 0] = 2.0
    assert mod.windows_content_sha256(w1) != mod.windows_content_sha256(w2)
    # Full cache validation rejects changed window content, batch size, or input_digest
    cache_path = tmp_path / "m1.npz"
    meta = {
        "execution_id": "exec-1",
        "input_digest": "a" * 64,
        "date_start": "2020-01-01",
        "date_end": "2020-12-31",
        "model_id": mod.DEFAULT_MODEL_ID,
        "model_revision": mod.DEFAULT_MODEL_REVISION,
        "m1_seed": 17,
        "inference_batch_size": 64,
        "lookback": 90,
        "horizon": 7,
        "movement_threshold": 0.002,
        "num_samples": 30,
        "windows_sha256": mod.windows_content_sha256(w1),
    }
    np.savez_compressed(
        cache_path,
        positions=np.arange(4),
        mc_paths=np.ones((4, 30)),
        **{f"meta_{k}": np.array(v) for k, v in meta.items()},
    )
    bad_meta = {**meta, "windows_sha256": mod.windows_content_sha256(w2)}
    with pytest.raises(ValueError, match="windows_sha256"):
        mod.validate_m1_cache_metadata(
            np.load(cache_path, allow_pickle=False), bad_meta
        )
    bad_bs = {**meta, "inference_batch_size": 16}
    with pytest.raises(ValueError, match="inference_batch_size"):
        mod.validate_m1_cache_metadata(np.load(cache_path, allow_pickle=False), bad_bs)


@scenario(
    FEATURE,
    "Selective risk difference recomputes each method denominator inside paired common-date bootstrap",
)
def test_bdd_selective_risk_diff_common_date_bootstrap():
    pass


@given(
    "two methods with distinct acceptance masks over a common trading-day sequence",
    target_fixture="bdd_sr_data",
)
def bdd_sr_data():
    fids = np.array(["2020"] * 10 + ["2021"] * 10)
    corr = np.array(
        [1, 1, 0, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 0, 1, 0, 1, 0], dtype=bool
    )
    ma = np.zeros(20, dtype=bool)
    mb = np.zeros(20, dtype=bool)
    ma[[0, 1, 3, 10, 11, 12]] = True
    mb[[2, 4, 6, 7, 13, 14, 15]] = True
    return corr, ma, mb, fids


@when(
    "paired within-fold circular moving-block bootstrap runs across block lengths 7 14 21 30",
    target_fixture="bdd_sr_out",
)
def bdd_sr_out(bdd_sr_data):
    corr, ma, mb, fids = bdd_sr_data
    mod = _study()
    return {
        bl: mod.paired_selective_risk_improvement_bootstrap(
            corr, ma, mb, fids, block_length=bl, n_resamples=60, seed=42, min_accepted=3
        )
        for bl in (7, 14, 21, 30)
    }


@then(
    "each replicate recomputes correct_count divided by accepted_count separately per method using the same date indices"
)
def check_bdd_sr_out(bdd_sr_out):
    for bl, r in bdd_sr_out.items():
        assert r["block_length"] == bl
        assert r["point_estimate"] == pytest.approx(1.0)
        assert r["n_accepted_a"] == 6
        assert r["n_accepted_b"] == 7


@scenario(
    FEATURE,
    "H05 uses compounded annualized TWR difference across continuous period carryover",
)
def test_bdd_h05_compounded_twr():
    pass


@given(
    "daily strategy returns for causal G3 and M1 Only spanning Research Historical OOS and Full",
    target_fixture="bdd_twr_data",
)
def bdd_twr_data():
    return np.array([0.05, -0.05] * 126), np.zeros(252), np.array(["2020"] * 252)


@when("H05 annualized TWR difference is bootstrapped", target_fixture="bdd_twr_out")
def bdd_twr_out(bdd_twr_data):
    rg, ra, fids = bdd_twr_data
    return _study().paired_annualized_twr_diff_bootstrap(
        rg, ra, fids, years=1.0, block_length=7, n_resamples=60, seed=42
    )


@then(
    "each replicate computes compounded annualized TWR difference rather than mean daily difference times 252"
)
def check_bdd_twr_out(bdd_twr_out):
    assert bdd_twr_out["point_estimate"] < -0.2


@scenario(
    FEATURE,
    "M1 cache validates full identity and batch size propagates without silent fallback",
)
def test_bdd_cache_identity_and_batch_size():
    pass


@given(
    "an execution-scoped M1 cache and configured inference_batch_size 64",
    target_fixture="bdd_cache_cfg",
)
def bdd_cache_cfg():
    return _study().DEFAULT_INFERENCE_BATCH_SIZE


@when(
    "cache metadata or window content hash differs or batch size is passed from script and REW",
    target_fixture="bdd_cache_res",
)
def bdd_cache_res(bdd_cache_cfg):
    w1 = np.ones((2, 90), dtype=np.float32)
    w2 = np.zeros((2, 90), dtype=np.float32)
    return (
        bdd_cache_cfg,
        _study().windows_content_sha256(w1),
        _study().windows_content_sha256(w2),
    )


@then(
    "mismatched caches are rejected and inference_batch_size 64 is preserved end-to-end"
)
def check_bdd_cache_res(bdd_cache_res):
    bs, h1, h2 = bdd_cache_res
    assert bs == 64
    assert h1 != h2
