"""Network-free integration fixture executed in the locked Framework environment."""

import csv
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import yfinance as yf

from scripts.core_rotation_paper_simulation import (
    download_bars,
    member_mapping,
    simulate,
    validate_inputs,
    windows,
)

as_of = datetime.fromisoformat("2026-12-07T22:00:00+00:00")
start, report, sessions = windows(as_of)
rows = {}
first_recent = next(i for i, day in enumerate(sessions) if day >= report)
for symbol, provider in member_mapping().items():
    records = []
    for i, day in enumerate(sessions):
        price = 100.0
        if symbol == "AAPL":
            if first_recent - 3 <= i <= first_recent + 1:
                price = 84.0
            elif i > first_recent + 1:
                price = 90.0
        if symbol == "MSFT" and i >= len(sessions) - 2:
            price = 84.0
        if symbol == "VOO" and i > first_recent + 1:
            price = 108.0
        dividend = 0.0
        if symbol == "VOO" and i == first_recent - 1:
            dividend = 1.0
        elif symbol == "AAPL" and i == first_recent:
            dividend = 0.5
        records.append(
            [price, price * 1.001, price * 0.999, price, price, dividend, 0.0]
        )
    rows[provider] = pd.DataFrame(
        records,
        index=pd.DatetimeIndex(sessions),
        columns=[
            "Open",
            "High",
            "Low",
            "Close",
            "Adj Close",
            "Dividends",
            "Stock Splits",
        ],
    )
frame = pd.concat(rows, axis=1)
with patch.object(yf, "download", return_value=frame) as download:
    bars, a, b, c, version = download_bars(as_of)
    assert (a, b, c) == (start, report, sessions)
    kwargs = download.call_args.kwargs
    assert kwargs["auto_adjust"] is False and kwargs["actions"] is True
    assert kwargs["start"] == start.isoformat()
    assert len(download.call_args.args[0]) == 87
bad_bars = {
    **bars,
    "AAPL": {d: bar for d, bar in bars["AAPL"].items() if d != sessions[-1]},
}
try:
    validate_inputs(bad_bars, sessions)
except ValueError as exc:
    assert "Incomplete session coverage" in str(exc)
else:
    raise AssertionError("Missing stock bar was silently accepted")
output = Path(sys.argv[1])
simulate(
    bars,
    as_of=as_of,
    start=start,
    report=report,
    sessions=sessions,
    provider_version=version,
    output=output,
    execution_id="synthetic-fixture",
)
closed = list(csv.DictReader((output / "recent_closed_trades.csv").open()))
assert len(closed) == 3
assert all(
    r["entry_date"] < report.isoformat() <= r["exit_date"] and r["instrument"] == "AAPL"
    for r in closed
)
positions = list(csv.DictReader((output / "open_positions.csv").open()))
assert len(positions) == 3 and all(r["instrument"] == "MSFT" for r in positions)

constant = {sym: bars["VOO"] for sym in bars}
simulate(
    constant,
    as_of=as_of,
    start=start,
    report=report,
    sessions=sessions,
    provider_version=version,
    output=output.parent / "paper-zero",
    execution_id="zero-fixture",
)
assert not list(
    csv.DictReader((output.parent / "paper-zero" / "recent_trades.csv").open())
)
