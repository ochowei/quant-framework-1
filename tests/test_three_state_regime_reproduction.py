"""Characterize the imported three-state research wrapper without market-data runs."""

import csv
import json

import pytest

from scripts import three_state_regime_reproduction as study


def test_default_command(tmp_path):
    args = study.parse_args(
        ["--repo-root", str(tmp_path), "--exploratory-union", "--dry-run"]
    )
    command, output = study.build_command(args)
    assert command[:3] == ["uv", "run", "--project"]
    assert command[4:7] == ["--locked", "selective-prediction", "regime-allocation"]
    assert command[command.index("--calendar-mode") + 1] == "observed_union"
    assert command[command.index("--start") + 1] == "2026-04-10"
    assert command[command.index("--research-end") + 1] == "2026-04-09"
    assert command[command.index("--signal-split-mode") + 1] == "raw_split_aware"
    assert "--apply-splits" in command
    assert json.loads(command[command.index("--regime-weights-json") + 1]) == {
        "warmup": {},
        "all_above": {"00631L.TW": 1.0},
        "partial_above": {"0050.TW": 1.0},
        "all_below": {},
    }
    assert output.parent == tmp_path / "outputs" / "local" / study.ASSET
    assert not output.exists()


def test_execution_requires_rights_confirmation():
    with pytest.raises(SystemExit):
        study.parse_args(["--exploratory-union"])


def test_calendar_requires_hash(tmp_path):
    with pytest.raises(SystemExit):
        study.parse_args(["--calendar", str(tmp_path / "calendar.json"), "--dry-run"])


def test_fixed_period_omits_research_split(tmp_path):
    args = study.parse_args(
        [
            "--repo-root",
            str(tmp_path),
            "--calendar",
            str(tmp_path / "calendar.json"),
            "--calendar-sha256",
            "a" * 64,
            "--fixed-period",
            "--dry-run",
        ]
    )
    command, _ = study.build_command(args)
    assert "--research-start" not in command
    assert "--calendar-mode" not in command
    assert command[command.index("--calendar-sha256") + 1] == "a" * 64


def test_metrics_are_copied_without_recalculation(tmp_path):
    metrics = {name: {"twr": 0.25, "xirr": None} for name in study.STRATEGIES}
    (tmp_path / "comparison.json").write_text(
        json.dumps({"periods": {"full": {"metrics": metrics}}}), encoding="utf-8"
    )
    study.write_metrics(tmp_path)
    with (tmp_path / "metrics.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 3
    assert {row["strategy"] for row in rows} == set(study.STRATEGIES)
    assert all(row["twr"] == "0.25" and row["xirr"] == "" for row in rows)
    with pytest.raises(FileExistsError):
        study.write_metrics(tmp_path)
