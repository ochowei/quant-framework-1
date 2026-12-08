"""Regression coverage for evaluation, snapshot inputs and numeric boundaries."""

import hashlib
import json

import pandas as pd
import pytest
from selective_prediction.data import load_prices
from selective_prediction.evaluation import metrics, risk_coverage


def _single_file_snapshot(tmp_path, contents):
    prices = tmp_path / "prices.csv"
    prices.write_bytes(contents)
    manifest = tmp_path / "snapshot.yaml"
    manifest.write_text(f"id: test\nsha256: '{hashlib.sha256(contents).hexdigest()}'\n")
    return prices, manifest


@pytest.mark.requirement("SP-006")
@pytest.mark.parametrize(
    ("accepted", "expected"),
    [
        ([True, True], (2, 0, 1.0, 0.5)),
        ([False, False], (0, 2, 0.0, None)),
        ([], (0, 0, None, None)),
    ],
)
def test_evaluation_acceptance_boundaries_are_json_safe(accepted, expected):
    correct = pd.Series([True, False][: len(accepted)], dtype=bool)
    mask = pd.Series(accepted, dtype=bool)
    result = metrics(correct, mask, pd.Series([False] * len(mask), dtype=bool))

    assert (
        result["accepted"],
        result["rejected"],
        result["coverage"],
        result["selective_risk"],
    ) == expected
    assert result["precision"] is None
    assert result["accuracy"] == (0.5 if accepted else None)
    assert json.loads(json.dumps(result, allow_nan=False)) == result


@pytest.mark.requirement("SP-006", "SP-009")
def test_zero_realized_predictions_have_an_empty_ex_post_curve():
    correct = pd.Series(dtype=bool)
    scores = pd.Series(dtype=float)

    assert metrics(correct, correct, correct) == {
        "evaluated": 0,
        "accepted": 0,
        "rejected": 0,
        "coverage": None,
        "accuracy": None,
        "precision": None,
        "selective_risk": None,
    }
    assert risk_coverage(correct, scores) == []


@pytest.mark.requirement("SP-001", "SNAP-007")
def test_single_file_snapshot_verifies_the_actual_bytes(tmp_path):
    payload = b"Date,Close\n2020-01-01,100\n2020-01-02,101\n"
    prices, manifest = _single_file_snapshot(tmp_path, payload)
    prices.write_bytes(payload + b"\n")

    with pytest.raises(ValueError, match="registered SHA-256"):
        load_prices(prices, manifest, "Close")


@pytest.mark.requirement("SP-001", "SNAP-008", "SNAP-009", "SNAP-010")
def test_collection_snapshot_checks_canonical_manifest_path_and_member_bytes(
    tmp_path,
):
    import hashlib
    import json

    import yaml

    payloads = {
        "stocks/A.csv": b"Date,Close\n2020-01-01,100\n",
        "indices/B.csv": b"Date,Close\n2020-01-01,200\n",
    }
    members = [
        {"path": path, "sha256": hashlib.sha256(contents).hexdigest()}
        for path, contents in payloads.items()
    ]
    canonical = json.dumps(
        sorted(members, key=lambda item: item["path"]),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    manifest = {
        "id": "collection",
        "hash_scope": "manifest",
        "sha256": hashlib.sha256(canonical.encode()).hexdigest(),
        "members": sorted(members, key=lambda item: item["path"]),
    }
    manifest_path = tmp_path / "snapshot.yaml"
    manifest_path.write_text(yaml.safe_dump(manifest))
    member_path = tmp_path / "A.csv"
    member_path.write_bytes(payloads["stocks/A.csv"])

    series, provenance = load_prices(
        member_path, manifest_path, "Close", "stocks/A.csv"
    )
    assert series.tolist() == [100]
    assert provenance["member"] == "stocks/A.csv"
    assert provenance["manifest_digest"] == manifest["sha256"]

    member_path.write_bytes(payloads["stocks/A.csv"] + b"\n")
    with pytest.raises(ValueError, match="registered SHA-256"):
        load_prices(member_path, manifest_path, "Close", "stocks/A.csv")


@pytest.mark.requirement("SP-001", "SNAP-008", "SNAP-009", "SNAP-010")
@pytest.mark.parametrize("mismatch", ["manifest", "member", "path", "unsafe_path"])
def test_collection_snapshot_rejects_manifest_member_and_path_mismatches(
    tmp_path, mismatch
):
    import hashlib

    import yaml

    payload = b"Date,Close\n2020-01-01,100\n"
    member = {"path": "stocks/A.csv", "sha256": hashlib.sha256(payload).hexdigest()}
    declared = member.copy()
    manifest = {
        "id": "collection",
        "hash_scope": "manifest",
        "sha256": hashlib.sha256(b"wrong manifest").hexdigest(),
        "members": [declared],
    }
    if mismatch == "manifest":
        manifest["sha256"] = hashlib.sha256(b"wrong manifest").hexdigest()
    elif mismatch == "member":
        declared["sha256"] = "0" * 64
        canonical = json.dumps(
            [declared], sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        manifest["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    elif mismatch == "path":
        canonical = json.dumps(
            [declared], sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        manifest["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    elif mismatch == "unsafe_path":
        declared["path"] = "../A.csv"
        canonical = json.dumps(
            [declared], sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        manifest["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    manifest_path = tmp_path / "snapshot.yaml"
    manifest_path.write_text(yaml.safe_dump(manifest))
    prices = tmp_path / "A.csv"
    prices.write_bytes(payload)

    with pytest.raises(ValueError):
        load_prices(
            prices,
            manifest_path,
            "Close",
            (
                "stocks/B.csv"
                if mismatch == "path"
                else "../A.csv"
                if mismatch == "unsafe_path"
                else "stocks/A.csv"
            ),
        )


@pytest.mark.requirement("SP-001")
@pytest.mark.parametrize(
    "row",
    [
        "2020-02-30,100",  # impossible calendar date
        "2020-01-02,nan",
        "2020-01-02,inf",
        "2020-01-02,-inf",
    ],
)
def test_input_rejects_invalid_dates_and_non_finite_prices(tmp_path, row):
    payload = f"Date,Close\n2020-01-01,100\n{row}\n".encode()
    prices, manifest = _single_file_snapshot(tmp_path, payload)

    with pytest.raises((ValueError, OverflowError)):
        load_prices(prices, manifest, "Close")
