"""Pinned input and temporal utilities shared by selective prediction workflows."""

import hashlib
import io
import json
from pathlib import PurePosixPath

import numpy as np
import pandas as pd
import yaml

from .contracts import MarketData, MarketObservation


def load_prices(path, manifest_path, price_column, member=None):
    manifest = yaml.safe_load(manifest_path.read_text())
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if manifest.get("hash_scope") == "manifest":
        members = manifest.get("members")
        if not isinstance(members, list) or not members:
            raise ValueError("Collection Snapshot requires a nonempty member list")
        for item in members:
            if not isinstance(item, dict):
                raise TypeError("Snapshot members must be mappings")
            member_path = item.get("path")
            if (
                not isinstance(member_path, str)
                or not member_path
                or "\\" in member_path
            ):
                raise ValueError("Snapshot member paths must be safe relative paths")
            parsed_path = PurePosixPath(member_path)
            if (
                parsed_path.is_absolute()
                or any(part in ("", ".", "..") for part in member_path.split("/"))
                or not parsed_path.parts
            ):
                raise ValueError("Snapshot member paths must be safe relative paths")
        members = sorted(members, key=lambda item: item["path"])
        canonical = json.dumps(
            members, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        if hashlib.sha256(canonical.encode()).hexdigest() != manifest["sha256"]:
            raise ValueError("Snapshot manifest digest mismatch")
        hashes = {item["path"]: item["sha256"] for item in members}
        if member not in hashes or PurePosixPath(member).name != path.name:
            raise ValueError("Specify the registered member path for this file")
        expected = hashes[member]
    else:
        if member is not None:
            raise ValueError("Member paths require a collection manifest")
        expected = manifest["sha256"]
    if digest != expected:
        raise ValueError("Input bytes differ from the registered SHA-256")
    raw_frame = pd.read_csv(
        io.BytesIO(raw), usecols=["Date", price_column], dtype={"Date": str}
    )
    if not raw_frame["Date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").fillna(False).all():
        raise ValueError("Date must be an ISO session date")
    dates = pd.DatetimeIndex(pd.to_datetime(raw_frame["Date"], format="%Y-%m-%d"))
    values = pd.to_numeric(raw_frame[price_column], errors="raise").to_numpy(
        dtype=float
    )
    if not len(dates) or not dates.is_monotonic_increasing or dates.has_duplicates:
        raise ValueError("Prices must contain unique, ascending session dates")
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Prices must be finite and strictly positive")
    provenance = {
        "snapshot": manifest["id"],
        "dataset_id": manifest.get("dataset_id"),
        "dataset_version": manifest.get("dataset_version"),
        "source": manifest.get("source_id"),
        "point_in_time": manifest.get("validation", {}).get(
            "point_in_time", "unverified"
        ),
        "manifest_digest": manifest["sha256"],
        "member": member,
        "input_digest": digest,
        "price_column": price_column,
        "first_session": str(dates[0].date()),
        "last_session": str(dates[-1].date()),
        "rows": len(dates),
    }
    return pd.Series(values, index=dates), provenance


def market_data_from_verified_prices(
    close, provenance, instrument, price_field, *, dataset_id=None
):
    """Build MarketData only from prices already checked by load_prices."""
    observations = tuple(
        MarketObservation(session_date=timestamp.date(), price=float(price))
        for timestamp, price in close.items()
    )
    resolved_dataset_id = (
        dataset_id
        or provenance.get("dataset_id")
        or provenance.get("dataset_version")
        or provenance["snapshot"]
    )
    return MarketData(
        instrument=instrument,
        observations=observations,
        source_id=provenance["source"] or provenance["snapshot"],
        dataset_id=resolved_dataset_id,
        snapshot_id=provenance["snapshot"],
        member=provenance.get("member"),
        input_sha256=provenance["input_digest"],
        price_field=price_field,
        frequency="daily",
    )


class SnapshotDataInput:
    """Adapt the existing byte-verifying Snapshot loader to MarketData."""

    def __init__(self, manifest_path, *, dataset_id=None):
        self.manifest_path = manifest_path
        self.dataset_id = dataset_id

    def load(
        self,
        reference,
        *,
        instrument,
        price_field,
        member=None,
        dataset_id=None,
        include_actions: bool = False,
        price_unit: str | None = None,
        adjustment_semantics: str | None = None,
        require_split_actions: bool = False,
        require_dividend_actions: bool = False,
    ):
        close, provenance = load_prices(
            reference, self.manifest_path, price_field, member
        )
        if not include_actions:
            md = market_data_from_verified_prices(
                close,
                provenance,
                instrument,
                price_field,
                dataset_id=dataset_id or self.dataset_id,
            )
            if price_unit is None and adjustment_semantics is None:
                return md
            return MarketData(
                instrument=md.instrument,
                observations=md.observations,
                source_id=md.source_id,
                dataset_id=md.dataset_id,
                snapshot_id=md.snapshot_id,
                member=md.member,
                input_sha256=md.input_sha256,
                price_field=md.price_field,
                frequency=md.frequency,
                price_unit=price_unit,
                adjustment_semantics=adjustment_semantics,
            )

        raw_frame = pd.read_csv(reference, dtype={"Date": str})
        if require_split_actions and "Stock Splits" not in raw_frame.columns:
            raise ValueError("Stock Splits column required for split-aware signals")
        if require_dividend_actions and "Dividends" not in raw_frame.columns:
            raise ValueError("Dividends column required for dividend accounting")
        div_col = (
            pd.to_numeric(raw_frame["Dividends"], errors="raise").to_numpy(dtype=float)
            if "Dividends" in raw_frame.columns
            else np.zeros(len(raw_frame), dtype=float)
        )
        split_col = (
            pd.to_numeric(raw_frame["Stock Splits"], errors="raise").to_numpy(
                dtype=float
            )
            if "Stock Splits" in raw_frame.columns
            else np.ones(len(raw_frame), dtype=float)
        )
        if require_split_actions and (
            not np.isfinite(split_col).all() or (split_col < 0).any()
        ):
            raise ValueError("Stock Splits must contain finite nonnegative ratios")
        observations = tuple(
            MarketObservation(
                session_date=timestamp.date(),
                price=float(price),
                dividend=float(div_val),
                split_ratio=float(split_val) if split_val > 0.0 else 1.0,
            )
            for (timestamp, price), div_val, split_val in zip(
                close.items(), div_col, split_col, strict=True
            )
        )
        resolved_dataset_id = (
            dataset_id
            or self.dataset_id
            or provenance.get("dataset_id")
            or provenance.get("dataset_version")
            or provenance["snapshot"]
        )
        return MarketData(
            instrument=instrument,
            observations=observations,
            source_id=provenance["source"] or provenance["snapshot"],
            dataset_id=resolved_dataset_id,
            snapshot_id=provenance["snapshot"],
            member=provenance.get("member"),
            input_sha256=provenance["input_digest"],
            price_field=price_field,
            frequency="daily",
            price_unit=price_unit,
            adjustment_semantics=adjustment_semantics,
        )


def mature(frame, cutoff):
    """Rows with observed labels at or before cutoff. NaT fails the comparison."""
    return frame.loc[frame["target_end"] <= cutoff]


def label_returns(close, positions):
    """Align target closes and target availability to the input sessions."""
    dates = close.index.to_numpy(dtype="datetime64[ns]")
    values = close.to_numpy()
    available = positions < len(close)
    ends = np.full(len(close), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    future = np.full(len(close), np.nan)
    ends[available] = dates[positions[available]]
    future[available] = values[positions[available]]
    return pd.DataFrame(
        {"target_end": ends, "actual": future / values - 1}, index=close.index
    )
