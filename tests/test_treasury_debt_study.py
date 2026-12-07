"""Known-answer and adversarial checks for the descriptive study."""

import json

import pytest

from scripts.treasury_debt_study import analyze, cents


def response(rows):
    return json.dumps(
        {
            "data": rows,
            "meta": {"count": len(rows), "total-count": len(rows), "total-pages": 1},
            "links": {"next": None},
        }
    ).encode()


def row(day="2024-01-02", public="100.00", intra="20.00", total="120.00"):
    return {
        "record_date": day,
        "debt_held_public_amt": public,
        "intragov_hold_amt": intra,
        "tot_pub_debt_out_amt": total,
    }


def test_known_answer():
    result = analyze(response([row(), row("2024-01-03", "99.00", "20.00", "119.00")]))
    assert result["observation_count"] == 2
    assert result["net_change_cents"] == -100
    assert result["minimum_total_cents"] == 11900
    assert result["maximum_total_cents"] == 12000
    assert result["identity_violations"] == 0


@pytest.mark.parametrize("value", ["NaN", "-1.00", "1.001", None, 1.00])
def test_invalid_amount(value):
    with pytest.raises(ValueError):
        cents(value)


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [row(), row()],
        [row("2024-01-03"), row()],
        [row("2024-02-01")],
        [row(total="120.01")],
    ],
)
def test_invalid_records(rows):
    with pytest.raises(ValueError):
        analyze(response(rows))


def test_pagination():
    obj = json.loads(response([row()]))
    obj["links"]["next"] = "next"
    with pytest.raises(ValueError, match="pagination"):
        analyze(json.dumps(obj).encode())
