"""Multi-asset market data alignment, common evaluation windows, and portfolio state contracts."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .contracts import (
    ContractValidationError,
    CorporateActionEvent,
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    Selection,
)
from .interfaces import PredictionRequest, SelectivePredictionMethod


def _ident(value: str | None, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field} must be a non-empty string")


def _finite(value: float | None, field: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field} must be a finite number")
    if not math.isfinite(value):
        raise ContractValidationError(f"{field} must be finite")


def _session_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


def _known_late(obs: MarketObservation, session: date, timezone: str) -> bool:
    available = obs.available_at
    if isinstance(available, datetime):
        try:
            available = available.astimezone(ZoneInfo(timezone)).date()
        except ZoneInfoNotFoundError as exc:
            raise ContractValidationError(
                "invalid timezone for observation availability"
            ) from exc
    return available is not None and available > session


@dataclass(frozen=True, slots=True)
class PortfolioMarketData:
    """Verified multi-asset daily observations under an explicit shared calendar."""

    portfolio_id: str
    assets: Mapping[str, MarketData]
    calendar: tuple[date, ...]
    calendar_id: str
    timezone: str
    currency: str
    execution_prices: Mapping[str, MarketData] | None = None
    periods_per_year: int = 252
    confirmed_suspensions: Mapping[str, tuple[date, ...]] | None = None
    suspension_source: str | None = None

    def __post_init__(self) -> None:
        for field_name in ("portfolio_id", "calendar_id", "timezone", "currency"):
            _ident(getattr(self, field_name), field_name)
        if not isinstance(self.assets, Mapping) or not self.assets:
            raise ContractValidationError("assets must be a non-empty mapping")
        for key, item in self.assets.items():
            _ident(key, "asset key")
            if not isinstance(item, MarketData):
                raise ContractValidationError(
                    f"asset {key!r} must be a validated MarketData instance"
                )
            if item.instrument != key:
                raise ContractValidationError(
                    f"asset key {key!r} does not match MarketData.instrument {item.instrument!r}"
                )
        if not self.calendar:
            raise ContractValidationError("calendar must be non-empty")
        if any(
            isinstance(day, datetime) or not isinstance(day, date)
            for day in self.calendar
        ):
            raise ContractValidationError("calendar entries must be date values")
        if list(self.calendar) != sorted(set(self.calendar)):
            raise ContractValidationError("calendar dates must be unique and ascending")
        if self.confirmed_suspensions:
            _ident(self.suspension_source, "suspension_source")
            for instrument, dates in self.confirmed_suspensions.items():
                if (
                    instrument not in self.assets
                    or list(dates) != sorted(set(dates))
                    or any(d not in self.calendar for d in dates)
                ):
                    raise ContractValidationError(
                        "invalid confirmed suspension instrument or session"
                    )
        if (
            isinstance(self.periods_per_year, bool)
            or not isinstance(self.periods_per_year, int)
            or self.periods_per_year < 1
        ):
            raise ContractValidationError("periods_per_year must be a positive integer")
        if self.execution_prices is not None:
            if not isinstance(self.execution_prices, Mapping):
                raise ContractValidationError("execution_prices must be a mapping")
            for key, item in self.execution_prices.items():
                if key not in self.assets:
                    raise ContractValidationError(
                        f"execution_prices contains unknown instrument {key!r}"
                    )
                if not isinstance(item, MarketData) or item.instrument != key:
                    raise ContractValidationError(
                        f"execution_prices[{key!r}] must be a matching MarketData"
                    )
                if item.corporate_actions and (
                    item.corporate_actions != self.assets[key].corporate_actions
                ):
                    raise ContractValidationError(
                        "independent actions must be supplied on the valuation series"
                    )


@dataclass(frozen=True, slots=True)
class CommonEvaluationWindow:
    """Predeclared common out-of-sample period with per-instrument training cutoffs."""

    start: date
    end: date
    training_cutoffs: Mapping[str, date]
    validation_cutoffs: Mapping[str, date] | None = None

    def __post_init__(self) -> None:
        for field_name in ("start", "end"):
            value = getattr(self, field_name)
            if isinstance(value, datetime) or not isinstance(value, date):
                raise ContractValidationError(f"{field_name} must be a date")
        if self.start > self.end:
            raise ContractValidationError("start must not follow end")
        if not isinstance(self.training_cutoffs, Mapping) or not self.training_cutoffs:
            raise ContractValidationError(
                "training_cutoffs must be a non-empty mapping"
            )
        for instrument, cutoff in self.training_cutoffs.items():
            _ident(instrument, "training_cutoffs instrument")
            if isinstance(cutoff, datetime) or not isinstance(cutoff, date):
                raise ContractValidationError(
                    f"training_cutoff for {instrument!r} must be a date"
                )
            if cutoff >= self.start:
                raise ContractValidationError(
                    f"training_cutoff {cutoff.isoformat()} for {instrument!r} "
                    f"must strictly precede common evaluation start {self.start.isoformat()}"
                )
        if self.validation_cutoffs is not None:
            for instrument, vcutoff in self.validation_cutoffs.items():
                _ident(instrument, "validation_cutoffs instrument")
                if isinstance(vcutoff, datetime) or not isinstance(vcutoff, date):
                    raise ContractValidationError(
                        f"validation_cutoff for {instrument!r} must be a date"
                    )
                if vcutoff >= self.start:
                    raise ContractValidationError(
                        f"validation_cutoff {vcutoff.isoformat()} for {instrument!r} "
                        f"must strictly precede common evaluation start {self.start.isoformat()}"
                    )
                if (
                    instrument in self.training_cutoffs
                    and vcutoff < self.training_cutoffs[instrument]
                ):
                    raise ContractValidationError(
                        f"validation_cutoff for {instrument!r} cannot precede training_cutoff"
                    )


@dataclass(frozen=True, slots=True)
class AlignedAssetState:
    """Causal per-instrument market and signal state at one portfolio session."""

    instrument: str
    session_date: date
    tradable: bool
    status: str
    observation: MarketObservation | None
    execution_price: float | None
    valuation_price: float | None
    prediction: Prediction | None
    selection: Selection | None
    signal_status: str
    signal_age_days: int | None = None
    valuation_stale: bool = False
    valuation_date: date | None = None
    corporate_actions: tuple[CorporateActionEvent, ...] = ()


@dataclass(frozen=True, slots=True)
class AlignedPortfolioSession:
    """Aligned multi-asset state for a single portfolio calendar session."""

    session_date: date
    assets: Mapping[str, AlignedAssetState]


def align_portfolio_sessions(
    market_data: PortfolioMarketData,
    window: CommonEvaluationWindow,
    *,
    predictions: Mapping[str, PredictionBatch] | None = None,
    missing_data_policy: str = "carry_valuation_non_tradable",
    max_signal_age_days: int = 0,
    apply_splits: bool = False,
) -> tuple[AlignedPortfolioSession, ...]:
    """Align multi-asset observations and optional signals over the common window causally."""
    if missing_data_policy not in ("carry_valuation_non_tradable", "reject"):
        raise ContractValidationError(
            "missing_data_policy must be 'carry_valuation_non_tradable' or 'reject'"
        )
    if isinstance(max_signal_age_days, bool) or max_signal_age_days < 0:
        raise ContractValidationError("max_signal_age_days must be nonnegative")

    sessions = tuple(
        day for day in market_data.calendar if window.start <= day <= window.end
    )
    if not sessions:
        raise ContractValidationError(
            "no portfolio calendar sessions fall within the CommonEvaluationWindow"
        )

    for instrument in market_data.assets:
        if instrument not in window.training_cutoffs:
            raise ContractValidationError(
                f"CommonEvaluationWindow missing training_cutoff for {instrument!r}"
            )

    obs_by_asset: dict[str, dict[date, MarketObservation]] = {
        instrument: {obs.session_date: obs for obs in series.observations}
        for instrument, series in market_data.assets.items()
    }
    exec_by_asset: dict[str, dict[date, MarketObservation]] = {}
    if market_data.execution_prices is not None:
        exec_by_asset = {
            instrument: {obs.session_date: obs for obs in series.observations}
            for instrument, series in market_data.execution_prices.items()
        }

    actions_by_asset = {
        instrument: series.actions_by_session()
        for instrument, series in market_data.assets.items()
    }
    session_set = set(sessions)
    for instrument, series in market_data.assets.items():
        if any(
            window.start <= event.effective_session <= window.end
            and event.effective_session not in session_set
            for event in series.corporate_actions
        ):
            raise ContractValidationError(
                f"corporate action session missing from calendar for {instrument!r}"
            )

    # Index signals strictly by (instrument, decision_date) and reject duplicates.
    signals_by_asset: dict[str, dict[date, tuple[Prediction, Selection]]] = {
        instrument: {} for instrument in market_data.assets
    }
    if predictions is not None:
        for instrument, batch in predictions.items():
            if instrument not in market_data.assets:
                raise ContractValidationError(
                    f"predictions contain unknown instrument {instrument!r}"
                )
            sel_map = {item.prediction_id: item for item in batch.selections}
            cutoff_limit = window.training_cutoffs[instrument]
            for pred in batch.predictions:
                if pred.instrument != instrument:
                    raise ContractValidationError(
                        f"prediction instrument {pred.instrument!r} does not match {instrument!r}"
                    )
                if pred.training_cutoff is not None:
                    tc = _session_date(pred.training_cutoff)
                    if tc > cutoff_limit:
                        raise ContractValidationError(
                            f"prediction training_cutoff {tc.isoformat()} exceeds "
                            f"window cutoff {cutoff_limit.isoformat()} for {instrument!r}"
                        )
                d_day = _session_date(pred.decision_time)
                if d_day in signals_by_asset[instrument]:
                    raise ContractValidationError(
                        f"duplicate signal for {instrument!r} on {d_day.isoformat()}"
                    )
                signals_by_asset[instrument][d_day] = (
                    pred,
                    sel_map[pred.prediction_id],
                )

    # Pre-seed causal prior valuation price strictly from sessions < window.start.
    last_price: dict[str, float | None] = {}
    last_date: dict[str, date | None] = {}
    for instrument, series in market_data.assets.items():
        prior = [
            obs
            for obs in series.observations
            if obs.session_date < window.start
            and not _known_late(
                obs, window.start - timedelta(days=1), market_data.timezone
            )
        ]
        last_price[instrument] = prior[-1].price if prior else None
        last_date[instrument] = prior[-1].session_date if prior else None
        if (
            prior
            and apply_splits
            and series.adjustment_semantics == "unadjusted_close"
        ):
            for day, events in actions_by_asset[instrument].items():
                if not prior[-1].session_date < day < window.start:
                    continue
                for event in events:
                    if event.kind == "split":
                        event.require_daily_availability()
                        last_price[instrument] /= event.value

    last_signal: dict[str, tuple[date, Prediction, Selection] | None] = {
        instrument: None for instrument in market_data.assets
    }

    aligned: list[AlignedPortfolioSession] = []
    for session in sessions:
        asset_states: dict[str, AlignedAssetState] = {}
        for instrument in sorted(market_data.assets):
            obs = obs_by_asset[instrument].get(session)
            exec_obs = (
                exec_by_asset[instrument].get(session)
                if instrument in exec_by_asset
                else obs
            )
            suspended = session in (market_data.confirmed_suspensions or {}).get(
                instrument, ()
            )
            if suspended and (obs is not None or exec_obs is not None):
                raise ContractValidationError(
                    "suspension conflicts with instrument observation"
                )
            late_obs = obs is not None and _known_late(
                obs, session, market_data.timezone
            )
            late_exec = exec_obs is not None and _known_late(
                exec_obs, session, market_data.timezone
            )
            events = actions_by_asset[instrument].get(session, ())
            if obs is not None and not late_obs:
                last_price[instrument] = obs.price
                last_date[instrument] = session
            elif (
                apply_splits
                and market_data.assets[instrument].adjustment_semantics
                == "unadjusted_close"
                and last_price[instrument] is not None
            ):
                for event in events:
                    if event.kind == "split":
                        event.require_daily_availability()
                        last_price[instrument] /= event.value
            if obs is None or exec_obs is None or late_obs or late_exec:
                if missing_data_policy == "reject":
                    raise ContractValidationError(
                        f"missing market observation for {instrument!r} on {session.isoformat()}"
                    )
                tradable = False
                status = "missing_data"
                if late_obs or late_exec:
                    status = "unavailable_data"
                if suspended:
                    status = "suspended"
                exec_price = None
                val_price = last_price[instrument]
            else:
                tradable = True
                status = "observed"
                exec_price = exec_obs.price
                val_price = obs.price
                last_price[instrument] = val_price

            sig_entry = signals_by_asset[instrument].get(session)
            if sig_entry is not None:
                pred, sel = sig_entry
                if _session_date(pred.information_cutoff) > session:
                    raise ContractValidationError(
                        f"signal information_cutoff follows session {session.isoformat()}"
                    )
                last_signal[instrument] = (session, pred, sel)
                signal_pred: Prediction | None = pred
                signal_sel: Selection | None = sel
                signal_status = sel.status.value
                signal_age: int | None = 0
            else:
                prev = last_signal[instrument]
                if prev is not None and max_signal_age_days > 0:
                    age = (session - prev[0]).days
                    if age <= max_signal_age_days:
                        signal_pred = prev[1]
                        signal_sel = prev[2]
                        signal_status = prev[2].status.value
                        signal_age = age
                    else:
                        signal_pred = None
                        signal_sel = None
                        signal_status = "expired"
                        signal_age = age
                else:
                    signal_pred = None
                    signal_sel = None
                    signal_status = "missing_prediction"
                    signal_age = None

            asset_states[instrument] = AlignedAssetState(
                instrument=instrument,
                session_date=session,
                tradable=tradable,
                status=status,
                observation=obs,
                execution_price=exec_price,
                valuation_price=val_price,
                prediction=signal_pred,
                selection=signal_sel,
                signal_status=signal_status,
                signal_age_days=signal_age,
                valuation_stale=last_date[instrument] is not None
                and last_date[instrument] != session,
                valuation_date=last_date[instrument],
                corporate_actions=events,
            )
        aligned.append(
            AlignedPortfolioSession(session_date=session, assets=asset_states)
        )
    return tuple(aligned)


@dataclass(frozen=True, slots=True)
class PositionState:
    """Signed position record for one instrument inside a multi-asset portfolio."""

    instrument: str
    quantity: float
    market_price: float | None
    target_weight: float
    actual_weight: float
    entry_price: float | None = None
    entry_date: date | None = None
    holding_sessions: int = 0

    def __post_init__(self) -> None:
        _ident(self.instrument, "instrument")
        for field_name in ("quantity", "target_weight", "actual_weight"):
            _finite(getattr(self, field_name), field_name)
        for field_name in ("market_price", "entry_price"):
            val = getattr(self, field_name)
            _finite(val, field_name, optional=True)
            if val is not None and val <= 0:
                raise ContractValidationError(f"{field_name} must be positive")
        if self.holding_sessions < 0:
            raise ContractValidationError("holding_sessions must be nonnegative")


@dataclass(frozen=True, slots=True)
class PortfolioTrade:
    """Executed simulated fill record with explicit decision vs execution timing."""

    trade_id: str
    portfolio_id: str
    strategy_id: str
    instrument: str
    decision_date: date
    execution_date: date
    side: str
    quantity_delta: float
    execution_price: float
    notional: float
    fee_amount: float
    slippage_amount: float
    reason: str
    tax_amount: float = 0.0

    def __post_init__(self) -> None:
        for field_name in (
            "trade_id",
            "portfolio_id",
            "strategy_id",
            "instrument",
            "reason",
        ):
            _ident(getattr(self, field_name), field_name)
        if self.side not in ("buy", "sell", "short", "cover"):
            raise ContractValidationError(
                "side must be one of 'buy', 'sell', 'short', or 'cover'"
            )
        if self.execution_date < self.decision_date:
            raise ContractValidationError("execution_date cannot precede decision_date")
        for field_name in (
            "quantity_delta",
            "execution_price",
            "notional",
            "fee_amount",
            "slippage_amount",
            "tax_amount",
        ):
            _finite(getattr(self, field_name), field_name)
        if self.execution_price <= 0:
            raise ContractValidationError("execution_price must be positive")
        if (
            self.notional < 0
            or self.fee_amount < 0
            or self.slippage_amount < 0
            or self.tax_amount < 0
        ):
            raise ContractValidationError(
                "notional, fee_amount, slippage_amount, and tax_amount must be nonnegative"
            )


@dataclass(frozen=True, slots=True)
class PortfolioDecision:
    """Decision-only target weights emitted at one portfolio session close."""

    decision_id: str
    portfolio_id: str
    strategy_id: str
    decision_date: date
    target_weights: Mapping[str, float]
    reasons: Mapping[str, str]

    def __post_init__(self) -> None:
        for field_name in ("decision_id", "portfolio_id", "strategy_id"):
            _ident(getattr(self, field_name), field_name)
        for inst, weight in self.target_weights.items():
            _ident(inst, "target_weights key")
            _finite(weight, f"target_weights[{inst}]")


@dataclass(frozen=True, slots=True)
class PortfolioSnapshot:
    """End-of-session multi-asset portfolio accounting snapshot."""

    snapshot_id: str
    portfolio_id: str
    strategy_id: str
    session_date: date
    cash: float
    collateral_reserved: float
    positions: Mapping[str, PositionState]
    gross_exposure: float
    net_exposure: float
    total_equity: float
    turnover: float
    transaction_cost: float
    currency: str
    max_gross_exposure: float = 1.0
    diagnostics: Mapping[str, Any] | None = None
    external_cash_flow: float = 0.0
    cumulative_invested_capital: float | None = None
    dividend_income: float = 0.0

    def __post_init__(self) -> None:
        for field_name in ("snapshot_id", "portfolio_id", "strategy_id", "currency"):
            _ident(getattr(self, field_name), field_name)
        for field_name in (
            "cash",
            "collateral_reserved",
            "gross_exposure",
            "net_exposure",
            "total_equity",
            "turnover",
            "transaction_cost",
            "max_gross_exposure",
            "external_cash_flow",
            "dividend_income",
        ):
            _finite(getattr(self, field_name), field_name)
        _finite(
            self.cumulative_invested_capital,
            "cumulative_invested_capital",
            optional=True,
        )
        if self.max_gross_exposure <= 0:
            raise ContractValidationError("max_gross_exposure must be positive")
        if (
            self.gross_exposure < 0
            or self.gross_exposure > self.max_gross_exposure + 1e-6
        ):
            raise ContractValidationError(
                f"gross_exposure {self.gross_exposure} exceeds max_gross_exposure {self.max_gross_exposure}"
            )
        if (
            self.collateral_reserved < -1e-9
            or self.turnover < 0
            or self.transaction_cost < 0
            or self.dividend_income < 0
        ):
            raise ContractValidationError(
                "collateral_reserved, turnover, transaction_cost, and dividend_income must be nonnegative"
            )
        if self.diagnostics is None:
            object.__setattr__(self, "diagnostics", {})


@dataclass(frozen=True, slots=True)
class PortfolioResultBatch:
    """Complete multi-asset portfolio simulation output (schema_version=1)."""

    portfolio_id: str
    strategy_id: str
    initial_capital: float
    currency: str
    periods_per_year: int
    decisions: tuple[PortfolioDecision, ...]
    trades: tuple[PortfolioTrade, ...]
    snapshots: tuple[PortfolioSnapshot, ...]
    method_id: str | None = None
    variant_id: str | None = None
    assumptions: Mapping[str, Any] | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ContractValidationError("schema_version must be 1")
        for field_name in ("portfolio_id", "strategy_id", "currency"):
            _ident(getattr(self, field_name), field_name)
        _finite(self.initial_capital, "initial_capital")
        if self.initial_capital <= 0:
            raise ContractValidationError("initial_capital must be positive")
        if isinstance(self.periods_per_year, bool) or self.periods_per_year < 1:
            raise ContractValidationError("periods_per_year must be positive")
        for opt_name in ("method_id", "variant_id"):
            val = getattr(self, opt_name)
            if val is not None:
                _ident(val, opt_name)
        snap_ids = [s.snapshot_id for s in self.snapshots]
        if len(set(snap_ids)) != len(snap_ids):
            raise ContractValidationError("snapshot_id values must be unique")
        trade_ids = [t.trade_id for t in self.trades]
        if len(set(trade_ids)) != len(trade_ids):
            raise ContractValidationError("trade_id values must be unique")
        if self.assumptions is None:
            object.__setattr__(self, "assumptions", {})


def collect_portfolio_predictions(
    market_data: PortfolioMarketData,
    *,
    method: SelectivePredictionMethod | None = None,
    methods: Mapping[str, SelectivePredictionMethod] | None = None,
    method_settings: Mapping[str, Any] | None = None,
    per_instrument_settings: Mapping[str, Mapping[str, Any]] | None = None,
    decision_times: tuple[date | datetime, ...] = (),
) -> dict[str, PredictionBatch]:
    """Run compatible SelectivePredictionMethod(s) across instruments with per-asset isolation."""
    if (method is None) == (methods is None):
        raise ContractValidationError(
            "supply either a shared method or per-instrument methods mapping"
        )
    collected: dict[str, PredictionBatch] = {}
    for instrument in sorted(market_data.assets):
        asset_data = market_data.assets[instrument]
        runner = method if method is not None else methods.get(instrument)
        if runner is None:
            raise ContractValidationError(
                f"no SelectivePredictionMethod configured for instrument {instrument!r}"
            )
        merged_settings: dict[str, Any] = dict(method_settings or {})
        if per_instrument_settings and instrument in per_instrument_settings:
            merged_settings.update(per_instrument_settings[instrument])
        request = PredictionRequest(
            market_data=asset_data,
            instrument=instrument,
            settings=merged_settings,
            decision_times=decision_times,
        )
        batch = runner.run(request)
        if any(pred.instrument != instrument for pred in batch.predictions):
            raise ContractValidationError(
                f"method emitted prediction for wrong instrument while running {instrument!r}"
            )
        collected[instrument] = batch
    return collected
