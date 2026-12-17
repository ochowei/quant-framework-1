"""Focused tests for shared market profile definitions and study argument helpers."""

from __future__ import annotations

import importlib
import importlib.util
from datetime import date


def _require_profiles_lib():
    spec = importlib.util.find_spec("libs.market_study_profiles")
    assert spec is not None, "libs.market_study_profiles is not implemented"
    return importlib.import_module("libs.market_study_profiles")


def test_shared_profiles_match_contract_defaults():
    lib = _require_profiles_lib()
    assert set(lib.PROFILES) == {"tw_2x", "spy_2x", "spy_3x"}
    tw = lib.PROFILES["tw_2x"]
    assert (tw.base, tw.leveraged) == ("0050.TW", "00631L.TW")
    assert tw.currency == "TWD"
    assert tw.coverage_end == date(2026, 12, 15)
    assert (tw.fee_bps, tw.sell_tax_bps) == (14.25, 10.0)
    assert tw.apply_splits is True

    for key, lev in (("spy_2x", "SSO"), ("spy_3x", "UPRO")):
        prof = lib.PROFILES[key]
        assert (prof.base, prof.leveraged) == ("SPY", lev)
        assert prof.currency == "USD"
        assert prof.coverage_end == date(2026, 12, 7)
        assert (prof.fee_bps, prof.sell_tax_bps) == (0.0, 0.0)
        assert prof.apply_splits is False


def test_build_profile_snapshot_specs_returns_expected_paths(tmp_path):
    lib = _require_profiles_lib()
    specs = lib.build_profile_snapshot_specs(tmp_path, lib.PROFILES["tw_2x"])
    assert specs["base"]["instrument"] == "0050.TW"
    assert specs["leveraged"]["instrument"] == "00631L.TW"
    assert specs["base"]["member"] == "etfs/0050.TW.csv"
    assert specs["leveraged"]["manifest"].name == "twse-taiwan-etfs-20261215.yaml"
