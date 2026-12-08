import hashlib

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.confidence import confidence
from selective_prediction.data import load_prices, mature
from selective_prediction.evaluation import metrics, risk_coverage
from selective_prediction.vard import VardSettings, ablations, rank, vard
from selective_prediction.vard_strategy import strategy_metrics


@scenario(
    "../features/selection-timing.feature",
    "A later target close is unavailable at the checkpoint",
)
def test_label_availability():
    pass


@given("two forward targets on consecutive sessions", target_fixture="frame")
def two_targets():
    dates = pd.date_range("2020-01-01", periods=3)
    return pd.DataFrame({"target_end": dates[1:]}, index=dates[:2])


@when("training is cut off at the first target session", target_fixture="train")
def training(frame):
    return mature(frame, frame["target_end"].iloc[0])


@then("only the first label is available")
def only_first(train, frame):
    pd.testing.assert_frame_equal(train, frame.iloc[:1])


@pytest.mark.requirement("SP-001")
@pytest.mark.parametrize("row", ["2020-01-02,101", "2020-01-01,101", "2020-01-02,0"])
def test_verified_input(tmp_path, row):
    prices = tmp_path / "price.csv"
    raw = f"Date,Close\n2020-01-01,100\n{row}\n".encode()
    prices.write_bytes(raw)
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(f"id: test\nsha256: '{hashlib.sha256(raw).hexdigest()}'\n")
    if row == "2020-01-02,101":
        assert load_prices(prices, manifest, "Close")[0].tolist() == [100, 101]
        prices.write_bytes(raw + b"\n")
    with pytest.raises(ValueError):
        load_prices(prices, manifest, "Close")


@pytest.mark.requirement("SP-004", "SP-005")
def test_vard_policies():
    assert np.isnan(rank([1.0], 2.0, 2))
    assert rank([0.0, 1.0, 3.0], 1.0, 2) == 0.5
    assert ablations(-1, 0.5, 0.75, 0.6) == (True, True, False, False)
    assert ablations(-1, 0.6, 0.6, 0.6) == (True, True, True, True)
    assert ablations(1, 0.0, 0.0, 0.6) == (False, False, False, False)


@pytest.mark.requirement("SP-006", "SP-009")
def test_evaluation():
    accepted = pd.Series([True, False, False])
    correct = pd.Series([False, True, True])
    result = metrics(correct, accepted, correct)
    assert (result["accepted"], result["rejected"], result["coverage"]) == (1, 2, 1 / 3)
    assert result["selective_risk"] == 1
    curve = risk_coverage(correct, pd.Series([0.2, 0.8, 0.6]))
    assert curve[0]["risk"] == 0
    assert accepted.tolist() == [True, False, False]


@pytest.fixture
def prices():
    dates = pd.bdate_range("2017-01-01", "2021-01-08")
    return pd.Series(
        100 * np.exp(np.random.default_rng(9).normal(0, 0.01, len(dates)).cumsum()),
        index=dates,
    )


@pytest.mark.requirement("SP-003", "SP-007")
def test_confidence_workflow(prices):
    short = confidence(prices.loc[:"2020-02-02"], "XYZ", "2020-01-02", "2020-02-01")
    long = confidence(prices, "XYZ", "2020-01-02", "2020-02-01")
    pd.testing.assert_frame_equal(
        short.drop(columns=["target_end", "actual"]),
        long.drop(columns=["target_end", "actual"]),
    )
    assert pd.isna(short["actual"].iloc[-1])
    assert set(short["instrument"]) == {"XYZ"}
    realized = short.dropna(subset=["actual"])
    assert (realized["target_end"] > realized["decision_date"]).all()
    assert (short["accepted"] == (short["confidence"] >= short["threshold"])).all()


@pytest.mark.requirement("SP-007", "SP-008")
def test_vard_workflow(prices):
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    rows = vard(prices, "XYZ", "2020-01-01", "2020-04-30", settings)
    assert len(rows) == 4
    assert (rows["checkpoint"] < rows["decision_date"]).all()
    assert rows[["aleatoric", "epistemic"]].ge(0).all(axis=None)
    assert rows["accepted"].equals(rows["accepted_D"])
    performance = strategy_metrics(rows).set_index("strategy")
    assert performance.loc["Buy and Hold", "transaction_cost"] == 0
    assert performance.loc["D", "coverage"] == rows["accepted_D"].mean()


@pytest.mark.requirement("SP-007")
def test_vard_rejects_missing_evaluation_checkpoint(prices):
    # January still has a December checkpoint, but March has no February checkpoint.
    missing = prices.loc[prices.index.to_period("M") != pd.Period("2020-02")]
    settings = VardSettings(
        iterations=12, ensembles=2, rank_window=2, min_train_rows=252
    )
    with pytest.raises(ValueError, match="missing a monthly checkpoint"):
        vard(missing, "XYZ", "2020-01-01", "2020-04-30", settings)
