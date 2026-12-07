"""Descriptive study of a pinned official Treasury response, in exact cents."""

import argparse
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

FIELDS = ("debt_held_public_amt", "intragov_hold_amt", "tot_pub_debt_out_amt")
START = date(2024, 1, 1)
END = date(2024, 1, 31)


def cents(value):
    """Parse an exact nonnegative USD string without floating-point arithmetic."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]{2}", value):
        raise ValueError("expected nonnegative USD with exactly two decimals")
    whole, fraction = value.split(".")
    return int(whole) * 100 + int(fraction)


def analyze(raw):
    """Validate the exact response and independently verify the daily accounting."""
    obj = json.loads(raw)
    rows = obj["data"]
    meta = obj["meta"]
    if not rows or len(rows) != meta["count"] or len(rows) != meta["total-count"]:
        raise ValueError("missing observations or incomplete response")
    if meta["total-pages"] != 1 or obj["links"].get("next"):
        raise ValueError("incomplete pagination")
    daily = []
    dates = []
    for row in rows:
        day = date.fromisoformat(row["record_date"])
        if not START <= day <= END or (dates and day <= dates[-1]):
            raise ValueError("date out of range, duplicate or unordered")
        if day.isoformat() != row["record_date"]:
            raise ValueError("noncanonical date")
        dates.append(day)
        public, intra, total = (cents(row[k]) for k in FIELDS)
        daily.append(
            {
                "date": day.isoformat(),
                "public_cents": public,
                "intragovernmental_cents": intra,
                "total_cents": total,
                "identity_error_cents": total - public - intra,
            }
        )

    totals = [row["total_cents"] for row in daily]
    violations = sum(row["identity_error_cents"] != 0 for row in daily)
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    missing_weekdays = [
        day.isoformat() for day in days if day.weekday() < 5 and day not in dates
    ]
    result = {
        "first_date": dates[0].isoformat(),
        "last_date": dates[-1].isoformat(),
        "observation_count": len(daily),
        "first_total_cents": totals[0],
        "last_total_cents": totals[-1],
        "net_change_cents": totals[-1] - totals[0],
        "minimum_total_cents": min(totals),
        "maximum_total_cents": max(totals),
        "identity_violations": violations,
        "missing_weekdays": missing_weekdays,
        "daily": daily,
    }
    # Cross-check directly from source strings with a separate arithmetic method.
    dec = [tuple(Decimal(row[k]) for k in FIELDS) for row in rows]
    for (public, intra, total), observed in zip(dec, daily, strict=True):
        assert (total - public - intra) * 100 == observed["identity_error_cents"]
        assert total * 100 == observed["total_cents"]
    balances = [row[2] for row in dec]
    assert balances[0] * 100 == result["first_total_cents"]
    assert balances[-1] * 100 == result["last_total_cents"]
    assert (balances[-1] - balances[0]) * 100 == result["net_change_cents"]
    assert min(balances) * 100 == result["minimum_total_cents"]
    assert max(balances) * 100 == result["maximum_total_cents"]
    if violations:
        raise ValueError(f"accounting identity failed on {violations} dates")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.sha256:
        raise ValueError("Snapshot SHA-256 mismatch")
    result = analyze(raw)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "daily"}))


if __name__ == "__main__":
    main()
