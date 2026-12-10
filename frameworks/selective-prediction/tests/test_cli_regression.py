"""End-to-end CLI checks against registered Snapshot inputs."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
from selective_prediction.vard_strategy import strategy_metrics

ROOT = Path(__file__).resolve().parents[3]
FRAMEWORK = ROOT / "frameworks" / "selective-prediction"


def _run_cli(arguments):
    return subprocess.run(
        [
            str(Path(sys.executable).with_name("selective-prediction")),
            *map(str, arguments),
        ],
        cwd=FRAMEWORK,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.requirement("SP-003")
def test_cli_rejects_confidence_parameter_outside_inclusive_bounds(tmp_path):
    completed = _run_cli(
        [
            "confidence",
            "--prices",
            tmp_path / "unused.csv",
            "--manifest",
            tmp_path / "unused.yaml",
            "--instrument",
            "XYZ",
            "--start",
            "2020-01-01",
            "--end",
            "2020-01-31",
            "--quantile",
            "1.01",
            "--output",
            tmp_path / "unused-output",
        ]
    )
    assert completed.returncode == 2
    assert "Quantile must be between zero and one" in completed.stderr


@pytest.mark.requirement("SP-001", "SP-003", "SP-006", "SP-007", "SP-009")
def test_confidence_cli_writes_contract_outputs_and_refuses_overwrite(tmp_path):
    prices = (
        ROOT / "datasets/market-data-daily/files/yahoo-finance-20261208/stocks/AAPL.csv"
    )
    manifest = ROOT / "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
    output = tmp_path / "confidence"
    arguments = [
        "confidence",
        "--prices",
        prices,
        "--manifest",
        manifest,
        "--member",
        "stocks/AAPL.csv",
        "--instrument",
        "AAPL",
        "--price-column",
        "Adj Close",
        "--start",
        "2019-01-02",
        "--end",
        "2019-01-08",
        "--seed",
        "19",
        "--output",
        output,
    ]

    completed = _run_cli(arguments)
    assert completed.returncode == 0, completed.stderr
    predictions_path = output / "predictions.csv"
    evaluation_path = output / "evaluation.json"
    run_path = output / "run.json"
    assert all(path.is_file() for path in (predictions_path, evaluation_path, run_path))

    predictions = pd.read_csv(predictions_path)
    evaluation = json.loads(evaluation_path.read_text())
    run = json.loads(run_path.read_text())
    assert {
        "instrument",
        "decision_date",
        "target_start",
        "target_end",
        "prediction",
        "accepted",
        "confidence",
        "threshold",
    }.issubset(predictions.columns)
    assert predictions["instrument"].eq("AAPL").all()
    assert predictions["prediction"].isin([0, 1]).all()
    assert (
        predictions["accepted"]
        .eq(predictions["confidence"] >= predictions["threshold"])
        .all()
    )
    realized = predictions.dropna(subset=["actual"])
    assert evaluation["evaluated"] == len(realized)
    assert evaluation["accepted"] == int(realized["accepted"].sum())
    assert evaluation["coverage"] == pytest.approx(
        evaluation["accepted"] / len(realized)
    )
    assert evaluation["ex_post_risk_coverage"]
    assert run["mode"] == "exploration"
    assert run["method"] == "confidence"
    assert run["input"]["member"] == "stocks/AAPL.csv"
    assert (
        run["input"]["input_digest"] == hashlib.sha256(prices.read_bytes()).hexdigest()
    )

    before = predictions_path.read_bytes()
    refused = _run_cli(arguments)
    assert refused.returncode == 2
    assert "Output directory already exists" in refused.stderr
    assert predictions_path.read_bytes() == before

    corrupt_dir = tmp_path / "corrupt"
    corrupt_dir.mkdir()
    corrupted = corrupt_dir / "AAPL.csv"
    corrupted.write_bytes(prices.read_bytes() + b"\n")
    bad = list(arguments)
    bad[bad.index("--prices") + 1] = corrupted
    bad[bad.index("--output") + 1] = tmp_path / "bad-input"
    rejected = _run_cli(bad)
    assert rejected.returncode == 1
    assert "Input bytes differ" in rejected.stderr
    assert not (tmp_path / "bad-input").exists()


@pytest.mark.requirement("SP-001", "SP-004", "SP-005", "SP-006", "SP-007", "SP-008")
def test_vard_cli_writes_predictions_evaluation_and_strategy(tmp_path):
    prices = (
        ROOT
        / "datasets/market-data-daily/files/finance-data-krx-20261208/indices/KOSPI200.KS.csv"
    )
    manifest = (
        ROOT / "datasets/market-data-daily/snapshots/finance-data-krx-20261208.yaml"
    )
    output = tmp_path / "vard"
    completed = _run_cli(
        [
            "vard",
            "--prices",
            prices,
            "--manifest",
            manifest,
            "--instrument",
            "KOSPI200.KS",
            "--start",
            "2022-01-01",
            "--end",
            "2022-03-31",
            "--iterations",
            "12",
            "--ensembles",
            "2",
            "--output",
            output,
        ]
    )
    assert completed.returncode == 0, completed.stderr
    assert all(
        (output / name).is_file()
        for name in ("predictions.csv", "evaluation.json", "run.json", "strategy.csv")
    )

    predictions = pd.read_csv(output / "predictions.csv")
    evaluation = json.loads((output / "evaluation.json").read_text())
    run = json.loads((output / "run.json").read_text())
    strategy = pd.read_csv(output / "strategy.csv").set_index("strategy")
    pd.testing.assert_frame_equal(
        strategy,
        strategy_metrics(predictions).set_index("strategy"),
        check_exact=False,
        rtol=1e-6,
        atol=1e-8,
    )
    assert {
        "instrument",
        "decision_date",
        "target_month",
        "target_start",
        "target_end",
        "prediction",
        "accepted_A",
        "accepted_B",
        "accepted_C",
        "accepted_D",
        "aleatoric",
        "epistemic",
        "aleatoric_rank",
        "epistemic_rank",
    }.issubset(predictions.columns)
    assert predictions["instrument"].eq("KOSPI200.KS").all()
    assert predictions["accepted"].eq(predictions["accepted_D"]).all()
    assert evaluation.keys() == {"A", "B", "C", "D"}
    realized = predictions.dropna(subset=["actual"])
    for variant in "ABCD":
        assert evaluation[variant]["evaluated"] == len(realized)
        assert evaluation[variant]["accepted"] == int(
            realized[f"accepted_{variant}"].sum()
        )
    assert "Buy and Hold" in strategy.index
    assert strategy.loc["Buy and Hold", "transaction_cost"] == 0
    assert run["mode"] == "exploration"
    assert run["method"] == "vard"
    assert (
        run["input"]["input_digest"] == hashlib.sha256(prices.read_bytes()).hexdigest()
    )

    before = (output / "strategy.csv").read_bytes()
    refused = _run_cli(
        [
            "vard",
            "--prices",
            prices,
            "--manifest",
            manifest,
            "--instrument",
            "KOSPI200.KS",
            "--start",
            "2022-01-01",
            "--end",
            "2022-03-31",
            "--iterations",
            "12",
            "--ensembles",
            "2",
            "--output",
            output,
        ]
    )
    assert refused.returncode == 2
    assert "Output directory already exists" in refused.stderr
    assert (output / "strategy.csv").read_bytes() == before
