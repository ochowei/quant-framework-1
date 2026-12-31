"""Core ETF + Selective Stock Rotation V0.2 portfolio strategy (SP-075)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from .contracts import ContractValidationError
from .portfolio_contracts import (
    PortfolioDecision,
    PortfolioResultBatch,
    PortfolioSnapshot,
    PortfolioTrade,
    PositionState,
)
from .portfolio_strategy import InstrumentCostConfig


@dataclass(frozen=True, slots=True)
class DailyBar:
    """Single-session OHLC, Adj Close, and corporate action record."""

    session_date: date
    open: float
    high: float
    low: float
    close: float
    adj_close: float
    dividend: float = 0.0
    split_ratio: float = 0.0


@dataclass(frozen=True, slots=True)
class CoreRotationConfig:
    """Configuration for Core ETF + Selective Stock Rotation V0.2."""

    drawdown_threshold: float
    take_profit_pct: float = 0.05
    stop_loss_pct: float | None = None
    max_holding_days: int = 10
    position_weight: float = 0.10
    max_positions: int = 4
    rs_short_window: int = 20
    rs_long_window: int = 60
    fee_bps: float = 0.0
    sell_tax_bps: float = 0.0
    slippage_bps: float = 0.0
    min_fee: float = 0.0
    core_symbol: str = "VOO"
    benchmark_symbol: str = "SPY"
    apply_splits: bool = False
    strategy_id: str = "core_stock_rotation_v02"
    portfolio_id: str = "core_stock_rotation_v02"
    currency: str = "USD"
    periods_per_year: int = 252
    # SP-077 CSR-ID V0.1 options (defaults preserve SP-075 B0 behavior exactly)
    entry_mode: str = "close_signal_next_open"
    rs_timing: str = "signal_close"
    funding_mode: str = "legacy_open"
    voo_funding_price: str = "open"
    intraday_path_mode: str = "conservative"
    require_rs20_eligible: bool = False
    allow_partial_allocation: bool = True
    sizing_basis: str = "open_equity"
    calendar_aligned_rs: bool = False
    dividend_timing: str = "eod_positions"
    # SP-079: opt-in; legacy default is unchanged.
    close_signal_policy: str = "legacy_once"

    def __post_init__(self) -> None:
        if not (0.0 < self.drawdown_threshold < 1.0):
            raise ContractValidationError("drawdown_threshold must be in (0, 1)")
        if self.take_profit_pct <= 0.0:
            raise ContractValidationError("take_profit_pct must be positive")
        if self.stop_loss_pct is not None and not (0.0 < self.stop_loss_pct < 1.0):
            raise ContractValidationError("stop_loss_pct must be in (0, 1) or None")
        if self.max_holding_days < 1:
            raise ContractValidationError("max_holding_days must be >= 1")
        if not (0.0 < self.position_weight <= 1.0):
            raise ContractValidationError("position_weight must be in (0, 1]")
        if self.max_positions < 1:
            raise ContractValidationError("max_positions must be >= 1")
        if self.position_weight * self.max_positions > 1.0 + 1e-12:
            raise ContractValidationError(
                "nominal max stock weight must not exceed 1.0"
            )
        if self.apply_splits:
            raise ContractValidationError(
                "Yahoo Finance OHLC is already split-adjusted; apply_splits must be False"
            )
        if self.entry_mode not in ("close_signal_next_open", "intraday_limit_touch"):
            raise ContractValidationError(f"Invalid entry_mode: {self.entry_mode!r}")
        if self.rs_timing not in ("signal_close", "prior_close"):
            raise ContractValidationError(f"Invalid rs_timing: {self.rs_timing!r}")
        if self.funding_mode not in ("legacy_open", "conditional_f1", "prefunded_f2"):
            raise ContractValidationError(
                f"Invalid funding_mode: {self.funding_mode!r}"
            )
        if self.voo_funding_price not in ("open", "low", "high"):
            raise ContractValidationError(
                f"Invalid voo_funding_price: {self.voo_funding_price!r}"
            )
        if self.intraday_path_mode not in ("conservative", "ohlc", "olhc"):
            raise ContractValidationError(
                f"Invalid intraday_path_mode: {self.intraday_path_mode!r}"
            )
        if self.sizing_basis not in ("open_equity", "prev_close_equity"):
            raise ContractValidationError(
                f"Invalid sizing_basis: {self.sizing_basis!r}"
            )
        if self.dividend_timing not in ("eod_positions", "pre_trade_holdings"):
            raise ContractValidationError(
                f"Invalid dividend_timing: {self.dividend_timing!r}"
            )
        if self.close_signal_policy not in (
            "legacy_once",
            "dd_once_window10",
            "dd_bb_retrigger_window10",
        ):
            raise ContractValidationError(
                f"Invalid close_signal_policy: {self.close_signal_policy!r}"
            )
        if self.close_signal_policy != "legacy_once" and (
            self.entry_mode != "close_signal_next_open"
            or self.rs_timing != "signal_close"
            or self.funding_mode != "legacy_open"
        ):
            raise ContractValidationError(
                "Fixed-window close policies require close_signal_next_open, signal_close, legacy_open"
            )
        if self.entry_mode == "intraday_limit_touch":
            if self.rs_timing != "prior_close":
                raise ContractValidationError(
                    "intraday_limit_touch requires rs_timing='prior_close'"
                )
            if self.funding_mode not in ("conditional_f1", "prefunded_f2"):
                raise ContractValidationError(
                    "intraday_limit_touch requires funding_mode in ('conditional_f1', 'prefunded_f2')"
                )
            if self.sizing_basis != "prev_close_equity":
                raise ContractValidationError(
                    "intraday_limit_touch requires sizing_basis='prev_close_equity'"
                )
        # Validate cost bounds via InstrumentCostConfig
        _ = self.cost_config()

    def cost_config(self) -> InstrumentCostConfig:
        return InstrumentCostConfig(
            buy_fee_bps=self.fee_bps,
            sell_fee_bps=self.fee_bps,
            min_fee=self.min_fee,
            sell_tax_bps=self.sell_tax_bps,
            slippage_bps=self.slippage_bps,
        )


@dataclass
class _StockPosition:
    instrument: str
    quantity: float
    entry_price: float
    entry_date: date
    entry_cost: float
    tp_price: float
    sl_price: float | None
    holding_sessions: int
    entry_notional: float
    rs20: float | None
    rs60: float | None


def _compute_trailing_return(adj_history: list[float], window: int) -> float | None:
    if len(adj_history) <= window:
        return None
    prev = adj_history[-(window + 1)]
    curr = adj_history[-1]
    if prev <= 0.0 or curr <= 0.0 or not (math.isfinite(prev) and math.isfinite(curr)):
        return None
    return curr / prev - 1.0


def _is_valid_bar(bar: DailyBar | None) -> bool:
    if bar is None:
        return False
    vals = (bar.open, bar.high, bar.low, bar.close, bar.adj_close)
    if not all(math.isfinite(v) and v > 0.0 for v in vals):
        return False
    if bar.high < max(bar.open, bar.close) - 1e-9:
        return False
    if bar.low > min(bar.open, bar.close) + 1e-9:
        return False
    return bar.high >= bar.low - 1e-9


def _compute_calendar_aligned_return(
    bars_map: Mapping[date, DailyBar],
    calendar: tuple[date, ...],
    end_idx: int,
    window: int,
) -> float | None:
    if end_idx < window or end_idx >= len(calendar):
        return None
    prev_bar = bars_map.get(calendar[end_idx - window])
    curr_bar = bars_map.get(calendar[end_idx])
    if prev_bar is None or curr_bar is None:
        return None
    prev = prev_bar.adj_close
    curr = curr_bar.adj_close
    if prev <= 0.0 or curr <= 0.0 or not (math.isfinite(prev) and math.isfinite(curr)):
        return None
    return curr / prev - 1.0


def compute_round_trip_trades(
    result: PortfolioResultBatch, core_symbol: str = "VOO"
) -> list[dict[str, Any]]:
    """Pair stock buy/sell PortfolioTrade records into round-trip trade summaries."""
    open_buys: dict[str, PortfolioTrade] = {}
    records: list[dict[str, Any]] = []
    # Map execution_date -> session index for holding day count (entry day = 1)
    session_idx = {snap.session_date: idx for idx, snap in enumerate(result.snapshots)}

    for tr in result.trades:
        if tr.instrument == core_symbol:
            continue
        if tr.side == "buy":
            open_buys[tr.instrument] = tr
        elif tr.side == "sell":
            buy = open_buys.pop(tr.instrument, None)
            if buy is None:
                continue
            buy_cost = buy.fee_amount + buy.tax_amount + buy.slippage_amount
            sell_cost = tr.fee_amount + tr.tax_amount + tr.slippage_amount
            total_cost = buy_cost + sell_cost
            gross_pnl = tr.notional - buy.notional
            net_pnl = gross_pnl - total_cost
            gross_ret = gross_pnl / buy.notional if buy.notional > 0 else 0.0
            net_ret = net_pnl / buy.notional if buy.notional > 0 else 0.0
            hold_days = (
                session_idx[tr.execution_date] - session_idx[buy.execution_date] + 1
                if tr.execution_date in session_idx
                and buy.execution_date in session_idx
                else 1
            )
            records.append(
                {
                    "instrument": tr.instrument,
                    "decision_date": buy.decision_date.isoformat(),
                    "entry_date": buy.execution_date.isoformat(),
                    "exit_date": tr.execution_date.isoformat(),
                    "holding_days": hold_days,
                    "entry_price": buy.execution_price,
                    "exit_price": tr.execution_price,
                    "entry_notional": buy.notional,
                    "exit_notional": tr.notional,
                    "gross_pnl": gross_pnl,
                    "net_pnl": net_pnl,
                    "gross_return": gross_ret,
                    "net_return": net_ret,
                    "total_cost": total_cost,
                    "exit_reason": tr.reason,
                }
            )
    return records


class CoreStockRotationStrategy:
    """Causal Core ETF + Selective Stock Rotation V0.2 engine."""

    def __init__(self, config: CoreRotationConfig) -> None:
        self.config = config
        self.cost = config.cost_config()

    def _buy_core(
        self,
        *,
        core_qty: float,
        cash: float,
        price: float,
        day: date,
        reason: str,
        apply_cost: bool,
        trades: list[PortfolioTrade],
        trade_seq: int,
        strategy_id: str,
    ) -> tuple[float, float, float, float, int]:
        if cash <= 1e-12 or price <= 0.0:
            return core_qty, cash, 0.0, 0.0, trade_seq
        if apply_cost:
            notional = self.cost.max_affordable_buy_notional(cash)
            if notional <= 1e-12:
                return core_qty, cash, 0.0, 0.0, trade_seq
            fee, tax, slip = self.cost.compute_trade_costs(notional, "buy")
        else:
            notional = cash
            fee, tax, slip = 0.0, 0.0, 0.0
        qty = notional / price
        core_qty += qty
        cash -= notional + fee + tax + slip
        if abs(cash) < 1e-9:
            cash = 0.0
        trade_seq += 1
        trades.append(
            PortfolioTrade(
                trade_id=f"{strategy_id}:{trade_seq}:{self.config.core_symbol}:{day.isoformat()}",
                portfolio_id=self.config.portfolio_id,
                strategy_id=strategy_id,
                instrument=self.config.core_symbol,
                decision_date=day,
                execution_date=day,
                side="buy",
                quantity_delta=qty,
                execution_price=price,
                notional=notional,
                fee_amount=fee,
                tax_amount=tax,
                slippage_amount=slip,
                reason=reason,
            )
        )
        return core_qty, cash, notional, fee + tax + slip, trade_seq

    def _sell_core_for_cash(
        self,
        *,
        needed_cash: float,
        core_qty: float,
        cash: float,
        price: float,
        day: date,
        reason: str,
        trades: list[PortfolioTrade],
        trade_seq: int,
        strategy_id: str,
    ) -> tuple[float, float, float, float, int]:
        if needed_cash <= 1e-12 or core_qty <= 1e-12 or price <= 0.0:
            return core_qty, cash, 0.0, 0.0, trade_seq
        sell_rate = (
            self.cost.sell_fee_bps + self.cost.sell_tax_bps + self.cost.slippage_bps
        ) / 10000.0
        gross_needed = needed_cash / (1.0 - sell_rate)
        if gross_needed * (self.cost.sell_fee_bps / 10000.0) < self.cost.min_fee:
            gross_needed = (needed_cash + self.cost.min_fee) / (
                1.0 - (self.cost.sell_tax_bps + self.cost.slippage_bps) / 10000.0
            )
        max_gross = core_qty * price
        notional = min(gross_needed, max_gross)
        if notional <= 1e-12:
            return core_qty, cash, 0.0, 0.0, trade_seq
        fee, tax, slip = self.cost.compute_trade_costs(notional, "sell")
        net_proceeds = notional - fee - tax - slip
        if net_proceeds <= 0.0:
            return core_qty, cash, 0.0, 0.0, trade_seq
        qty = notional / price
        core_qty = max(0.0, core_qty - qty)
        cash += net_proceeds
        trade_seq += 1
        trades.append(
            PortfolioTrade(
                trade_id=f"{strategy_id}:{trade_seq}:{self.config.core_symbol}:{day.isoformat()}",
                portfolio_id=self.config.portfolio_id,
                strategy_id=strategy_id,
                instrument=self.config.core_symbol,
                decision_date=day,
                execution_date=day,
                side="sell",
                quantity_delta=-qty,
                execution_price=price,
                notional=notional,
                fee_amount=fee,
                tax_amount=tax,
                slippage_amount=slip,
                reason=reason,
            )
        )
        return core_qty, cash, notional, fee + tax + slip, trade_seq

    def _max_core_liquidation_proceeds(self, core_qty: float, price: float) -> float:
        if core_qty <= 1e-12 or price <= 0.0:
            return 0.0
        max_gross = core_qty * price
        fee, tax, slip = self.cost.compute_trade_costs(max_gross, "sell")
        return max(0.0, max_gross - fee - tax - slip)

    def _sell_stock(
        self,
        *,
        pos: _StockPosition,
        price: float,
        day: date,
        reason: str,
        trades: list[PortfolioTrade],
        trade_seq: int,
        strategy_id: str,
    ) -> tuple[float, float, float, int]:
        notional = pos.quantity * price
        fee, tax, slip = self.cost.compute_trade_costs(notional, "sell")
        proceeds = max(0.0, notional - fee - tax - slip)
        trade_seq += 1
        trades.append(
            PortfolioTrade(
                trade_id=f"{strategy_id}:{trade_seq}:{pos.instrument}:{day.isoformat()}",
                portfolio_id=self.config.portfolio_id,
                strategy_id=strategy_id,
                instrument=pos.instrument,
                decision_date=day,
                execution_date=day,
                side="sell",
                quantity_delta=-pos.quantity,
                execution_price=price,
                notional=notional,
                fee_amount=fee,
                tax_amount=tax,
                slippage_amount=slip,
                reason=reason,
            )
        )
        return proceeds, notional, fee + tax + slip, trade_seq

    def run_core_buy_and_hold(
        self,
        *,
        calendar: tuple[date, ...],
        core_bars: Mapping[date, DailyBar],
        initial_capital: float = 100_000.0,
        strategy_id: str = "voo_buy_and_hold",
    ) -> PortfolioResultBatch:
        """Run 100% Core ETF Buy and Hold baseline with matching dividend reinvestment."""
        if not calendar:
            raise ContractValidationError("calendar must be non-empty")
        if initial_capital <= 0.0:
            raise ContractValidationError("initial_capital must be positive")

        core_sym = self.config.core_symbol
        core_qty = 0.0
        cash = initial_capital
        last_core_close: float | None = None
        trades: list[PortfolioTrade] = []
        decisions: list[PortfolioDecision] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0
        invested = False

        for day in calendar:
            session_turnover = 0.0
            session_cost = 0.0
            cbar = core_bars.get(day)
            if cbar is not None and not invested:
                core_qty, cash, tn, tc, trade_seq = self._buy_core(
                    core_qty=core_qty,
                    cash=cash,
                    price=cbar.open,
                    day=day,
                    reason="initial_core_allocation",
                    apply_cost=True,
                    trades=trades,
                    trade_seq=trade_seq,
                    strategy_id=strategy_id,
                )
                session_turnover += tn
                session_cost += tc
                invested = True

            if cbar is not None:
                last_core_close = cbar.close
                if cbar.dividend > 0.0 and core_qty > 0.0:
                    div_cash = core_qty * cbar.dividend
                    cash += div_cash
                    core_qty, cash, _, _, trade_seq = self._buy_core(
                        core_qty=core_qty,
                        cash=cash,
                        price=cbar.close,
                        day=day,
                        reason="dividend_reinvest",
                        apply_cost=False,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=strategy_id,
                    )

            val_price = cbar.close if cbar is not None else last_core_close
            core_val = core_qty * val_price if val_price is not None else 0.0
            total_equity = cash + core_val
            w_core = core_val / total_equity if total_equity > 0 else 0.0

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=self.config.portfolio_id,
                    strategy_id=strategy_id,
                    decision_date=day,
                    target_weights={core_sym: 1.0},
                    reasons={core_sym: "core_buy_and_hold"},
                )
            )
            snapshots.append(
                PortfolioSnapshot(
                    snapshot_id=f"{strategy_id}:{self.config.portfolio_id}:{day.isoformat()}",
                    portfolio_id=self.config.portfolio_id,
                    strategy_id=strategy_id,
                    session_date=day,
                    cash=cash,
                    collateral_reserved=0.0,
                    positions={
                        core_sym: PositionState(
                            instrument=core_sym,
                            quantity=core_qty,
                            market_price=val_price,
                            target_weight=1.0,
                            actual_weight=w_core,
                            entry_price=None,
                            entry_date=None,
                            holding_sessions=0,
                        )
                    },
                    gross_exposure=w_core,
                    net_exposure=w_core,
                    total_equity=total_equity,
                    turnover=session_turnover / total_equity
                    if total_equity > 0
                    else 0.0,
                    transaction_cost=session_cost,
                    currency=self.config.currency,
                    max_gross_exposure=1.0,
                    diagnostics={
                        "stock_slot_count": 0,
                        "stock_exposure": 0.0,
                        "voo_exposure": w_core,
                    },
                )
            )

        return PortfolioResultBatch(
            portfolio_id=self.config.portfolio_id,
            strategy_id=strategy_id,
            initial_capital=initial_capital,
            currency=self.config.currency,
            periods_per_year=self.config.periods_per_year,
            decisions=tuple(decisions),
            trades=tuple(trades),
            snapshots=tuple(snapshots),
            method_id="core_buy_and_hold",
            variant_id=core_sym,
            assumptions={
                "core_symbol": core_sym,
                "dividend_mode": "reinvest_at_close_zero_cost",
                "apply_splits": False,
                "fee_bps": self.config.fee_bps,
                "slippage_bps": self.config.slippage_bps,
                "sell_tax_bps": self.config.sell_tax_bps,
            },
        )

    def run(
        self,
        *,
        calendar: tuple[date, ...],
        core_bars: Mapping[date, DailyBar],
        benchmark_bars: Mapping[date, DailyBar],
        stock_bars: Mapping[str, Mapping[date, DailyBar]],
        initial_capital: float = 100_000.0,
    ) -> PortfolioResultBatch:
        """Execute Core ETF + Selective Stock Rotation V0.2 over calendar."""
        if not calendar:
            raise ContractValidationError("calendar must be non-empty")
        if initial_capital <= 0.0:
            raise ContractValidationError("initial_capital must be positive")

        cfg = self.config
        if cfg.entry_mode == "intraday_limit_touch":
            return self._run_intraday_limit_touch(
                calendar=calendar,
                core_bars=core_bars,
                benchmark_bars=benchmark_bars,
                stock_bars=stock_bars,
                initial_capital=initial_capital,
            )
        core_sym = cfg.core_symbol
        tickers = sorted(stock_bars.keys())

        core_qty = 0.0
        cash = initial_capital
        invested = False
        last_core_close: float | None = None
        last_stock_close: dict[str, float] = {}

        positions: dict[str, _StockPosition] = {}
        pending_entries: list[tuple[str, date, float | None, float | None]] = []
        fixed_close_policy = cfg.close_signal_policy != "legacy_once"
        bb_windows: dict[str, list[float]] = {sym: [] for sym in tickers}
        previous_lower: dict[str, float] = {}
        last_signal_index: dict[str, int] = {}
        pending_kinds: dict[str, str] = {}

        # Causal state for drawdown episodes and RS calculation
        running_ath_close: dict[str, float] = {}
        episode_triggered: dict[str, bool] = dict.fromkeys(tickers, False)
        stock_adj_hist: dict[str, list[float]] = {t: [] for t in tickers}
        spy_adj_hist: list[float] = []

        trades: list[PortfolioTrade] = []
        decisions: list[PortfolioDecision] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        for session_index, day in enumerate(calendar):
            close_events: list[dict[str, Any]] = []
            close_executions: list[dict[str, Any]] = []
            session_turnover = 0.0
            session_cost = 0.0
            sweep_proceeds = 0.0
            cbar = core_bars.get(day)
            bbar = benchmark_bars.get(day)

            # 0. Initial core ETF investment on first available core bar Open
            pre_trade_core_qty = core_qty
            pre_trade_stock_qty = {sym: pos.quantity for sym, pos in positions.items()}
            if cbar is not None and not invested:
                core_qty, cash, tn, tc, trade_seq = self._buy_core(
                    core_qty=core_qty,
                    cash=cash,
                    price=cbar.open,
                    day=day,
                    reason="initial_core_allocation",
                    apply_cost=True,
                    trades=trades,
                    trade_seq=trade_seq,
                    strategy_id=cfg.strategy_id,
                )
                session_turnover += tn
                session_cost += tc
                invested = True

            # 1. At Open: check open-gap exits for carry-over stock positions (t > entry_date)
            for sym in sorted(positions):
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if sbar is None:
                    continue
                if day > pos.entry_date:
                    gap_reason: str | None = None
                    if pos.sl_price is not None and sbar.open <= pos.sl_price:
                        gap_reason = "stop_loss_gap_open"
                    elif sbar.open >= pos.tp_price:
                        gap_reason = "take_profit_gap_open"
                    if gap_reason is not None:
                        proceeds, tn, tc, trade_seq = self._sell_stock(
                            pos=pos,
                            price=sbar.open,
                            day=day,
                            reason=gap_reason,
                            trades=trades,
                            trade_seq=trade_seq,
                            strategy_id=cfg.strategy_id,
                        )
                        cash += proceeds
                        sweep_proceeds += proceeds
                        session_turnover += tn
                        session_cost += tc
                        del positions[sym]

            # 2. At Open: execute pending entries scheduled at T-1 close
            def execution_outcome(
                sym: str,
                dec_date: date,
                status: str,
                *,
                outcomes=close_executions,
                execution_day=day,
                kinds=pending_kinds,
            ) -> None:
                if fixed_close_policy:
                    outcomes.append(
                        {
                            "ticker": sym,
                            "signal_date": dec_date.isoformat(),
                            "execution_date": execution_day.isoformat(),
                            "event_kind": kinds[sym],
                            "status": status,
                        }
                    )

            if fixed_close_policy and cbar is None:
                for sym, dec_date, _, _ in pending_entries:
                    execution_outcome(sym, dec_date, "missing_bar")
            entered_today: set[str] = set()
            if pending_entries and cbar is not None:
                # Equity at Open using current Open prices (fallback to last close if missing)
                core_open = cbar.open
                open_equity = cash + core_qty * core_open
                for sym, pos in positions.items():
                    sbar = stock_bars[sym].get(day)
                    px = (
                        sbar.open
                        if sbar is not None
                        else last_stock_close.get(sym, pos.entry_price)
                    )
                    open_equity += pos.quantity * px

                for sym, dec_date, rs20, rs60 in pending_entries:
                    if len(positions) >= cfg.max_positions:
                        if fixed_close_policy:
                            execution_outcome(sym, dec_date, "slot_limit")
                            continue
                        break
                    if sym in positions:
                        execution_outcome(sym, dec_date, "already_held")
                        continue
                    sbar = stock_bars[sym].get(day)
                    if (
                        sbar is None
                        or sbar.open <= 0.0
                        or (fixed_close_policy and not math.isfinite(sbar.open))
                    ):
                        execution_outcome(sym, dec_date, "missing_bar")
                        continue
                    target_notional = open_equity * cfg.position_weight
                    buy_rate = (
                        self.cost.buy_fee_bps + self.cost.slippage_bps
                    ) / 10000.0
                    required_cash = target_notional * (1.0 + buy_rate)
                    if (
                        target_notional * (self.cost.buy_fee_bps / 10000.0)
                        < self.cost.min_fee
                    ):
                        required_cash = (
                            target_notional * (1.0 + self.cost.slippage_bps / 10000.0)
                            + self.cost.min_fee
                        )

                    if cash < required_cash:
                        shortfall = required_cash - cash
                        core_qty, cash, tn_c, tc_c, trade_seq = (
                            self._sell_core_for_cash(
                                needed_cash=shortfall,
                                core_qty=core_qty,
                                cash=cash,
                                price=core_open,
                                day=day,
                                reason=f"fund_entry_{sym}",
                                trades=trades,
                                trade_seq=trade_seq,
                                strategy_id=cfg.strategy_id,
                            )
                        )
                        session_turnover += tn_c
                        session_cost += tc_c

                    max_buy_notional = self.cost.max_affordable_buy_notional(cash)
                    notional = min(target_notional, max_buy_notional)
                    if notional <= 1e-9:
                        execution_outcome(sym, dec_date, "insufficient_funds")
                        continue
                    fee, tax, slip = self.cost.compute_trade_costs(notional, "buy")
                    if notional + fee + tax + slip > cash + 1e-9:
                        execution_outcome(sym, dec_date, "insufficient_funds")
                        continue
                    cash -= notional + fee + tax + slip
                    if abs(cash) < 1e-9:
                        cash = 0.0
                    qty = notional / sbar.open
                    tp_price = sbar.open * (1.0 + cfg.take_profit_pct)
                    sl_price = (
                        sbar.open * (1.0 - cfg.stop_loss_pct)
                        if cfg.stop_loss_pct is not None
                        else None
                    )
                    positions[sym] = _StockPosition(
                        instrument=sym,
                        quantity=qty,
                        entry_price=sbar.open,
                        entry_date=day,
                        entry_cost=fee + tax + slip,
                        tp_price=tp_price,
                        sl_price=sl_price,
                        holding_sessions=1,  # entry day is holding day 1
                        entry_notional=notional,
                        rs20=rs20,
                        rs60=rs60,
                    )
                    entered_today.add(sym)
                    trade_seq += 1
                    trades.append(
                        PortfolioTrade(
                            trade_id=f"{cfg.strategy_id}:{trade_seq}:{sym}:{day.isoformat()}",
                            portfolio_id=cfg.portfolio_id,
                            strategy_id=cfg.strategy_id,
                            instrument=sym,
                            decision_date=dec_date,
                            execution_date=day,
                            side="buy",
                            quantity_delta=qty,
                            execution_price=sbar.open,
                            notional=notional,
                            fee_amount=fee,
                            tax_amount=tax,
                            slippage_amount=slip,
                            reason=(
                                "bb_retrigger_entry"
                                if fixed_close_policy and pending_kinds[sym] == "R"
                                else "drawdown_signal_entry"
                            ),
                        )
                    )
                    session_turnover += notional
                    session_cost += fee + tax + slip
                    execution_outcome(sym, dec_date, "filled")
            pending_entries = []
            pending_kinds = {}

            # 3. During session t: increment holding day for carry-over positions & check intraday High/Low exits
            for sym in sorted(positions):
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if sbar is None:
                    continue
                if sym not in entered_today:
                    pos.holding_sessions += 1

                hit_tp = sbar.high >= pos.tp_price
                hit_sl = pos.sl_price is not None and sbar.low <= pos.sl_price
                exit_price: float | None = None
                exit_reason: str | None = None
                if hit_sl and hit_tp:
                    exit_price = pos.sl_price
                    exit_reason = "stop_loss_intraday_conflict"
                elif hit_sl:
                    exit_price = pos.sl_price
                    exit_reason = "stop_loss_intraday"
                elif hit_tp:
                    exit_price = pos.tp_price
                    exit_reason = "take_profit_intraday"

                if exit_price is not None and exit_reason is not None:
                    proceeds, tn, tc, trade_seq = self._sell_stock(
                        pos=pos,
                        price=exit_price,
                        day=day,
                        reason=exit_reason,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    cash += proceeds
                    sweep_proceeds += proceeds
                    session_turnover += tn
                    session_cost += tc
                    del positions[sym]

            # 4. At Close: time exit on holding day == max_holding_days
            for sym in sorted(positions):
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if sbar is None:
                    continue
                if pos.holding_sessions >= cfg.max_holding_days:
                    proceeds, tn, tc, trade_seq = self._sell_stock(
                        pos=pos,
                        price=sbar.close,
                        day=day,
                        reason="max_holding_close",
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    cash += proceeds
                    sweep_proceeds += proceeds
                    session_turnover += tn
                    session_cost += tc
                    del positions[sym]

            # 5. At Close: sweep freed cash back into Core ETF (with core buy cost)
            if cbar is not None and sweep_proceeds > 1e-12 and cash > 1e-12:
                to_sweep = min(cash, sweep_proceeds)
                if to_sweep > 1e-12:
                    core_qty_new, cash_after, tn_s, tc_s, trade_seq = self._buy_core(
                        core_qty=core_qty,
                        cash=to_sweep,
                        price=cbar.close,
                        day=day,
                        reason="sweep_exit_proceeds_to_core",
                        apply_cost=True,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    core_qty = core_qty_new
                    cash = (cash - to_sweep) + cash_after
                    if abs(cash) < 1e-9:
                        cash = 0.0
                    session_turnover += tn_s
                    session_cost += tc_s

            # 6. At Close: ex-date dividends credited once & reinvested into Core ETF at Close (zero cost)
            if cbar is not None:
                last_core_close = cbar.close
                div_total = 0.0
                if cfg.dividend_timing == "pre_trade_holdings":
                    if cbar.dividend > 0.0 and pre_trade_core_qty > 0.0:
                        div_total += pre_trade_core_qty * cbar.dividend
                    for sym, qty in pre_trade_stock_qty.items():
                        sbar = stock_bars[sym].get(day)
                        if sbar is not None and sbar.dividend > 0.0:
                            div_total += qty * sbar.dividend
                else:
                    if cbar.dividend > 0.0 and core_qty > 0.0:
                        div_total += core_qty * cbar.dividend
                    for sym, pos in positions.items():
                        sbar = stock_bars[sym].get(day)
                        if sbar is not None and sbar.dividend > 0.0:
                            div_total += pos.quantity * sbar.dividend
                if div_total > 0.0:
                    core_qty_new, rem, _, _, trade_seq = self._buy_core(
                        core_qty=core_qty,
                        cash=div_total,
                        price=cbar.close,
                        day=day,
                        reason="dividend_reinvest",
                        apply_cost=False,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    core_qty = core_qty_new
                    cash += rem

            # 7. Mark to market at Close
            core_val_px = cbar.close if cbar is not None else last_core_close
            core_val = core_qty * core_val_px if core_val_px is not None else 0.0
            stock_val = 0.0
            for sym in tickers:
                sbar = stock_bars[sym].get(day)
                if sbar is not None:
                    last_stock_close[sym] = sbar.close
            for sym, pos in positions.items():
                px = last_stock_close.get(sym, pos.entry_price)
                stock_val += pos.quantity * px
            total_equity = cash + core_val + stock_val
            w_core = core_val / total_equity if total_equity > 0 else 0.0
            w_stocks = stock_val / total_equity if total_equity > 0 else 0.0

            pos_states: dict[str, PositionState] = {
                core_sym: PositionState(
                    instrument=core_sym,
                    quantity=core_qty,
                    market_price=core_val_px,
                    target_weight=max(0.0, 1.0 - w_stocks),
                    actual_weight=w_core,
                    entry_price=None,
                    entry_date=None,
                    holding_sessions=0,
                )
            }
            for sym, pos in sorted(positions.items()):
                px = last_stock_close.get(sym, pos.entry_price)
                w_sym = (pos.quantity * px / total_equity) if total_equity > 0 else 0.0
                pos_states[sym] = PositionState(
                    instrument=sym,
                    quantity=pos.quantity,
                    market_price=px,
                    target_weight=cfg.position_weight,
                    actual_weight=w_sym,
                    entry_price=pos.entry_price,
                    entry_date=pos.entry_date,
                    holding_sessions=pos.holding_sessions,
                )

            # 8. Causal Close signals & RS ranking for T+1 Open (no queuing!)
            prev_spy_r20 = _compute_trailing_return(spy_adj_hist, cfg.rs_short_window)
            prev_spy_r60 = _compute_trailing_return(spy_adj_hist, cfg.rs_long_window)
            if bbar is not None:
                spy_adj_hist.append(bbar.adj_close)
            spy_r20 = (
                prev_spy_r20
                if cfg.rs_timing == "prior_close"
                else _compute_trailing_return(spy_adj_hist, cfg.rs_short_window)
            )
            spy_r60 = (
                prev_spy_r60
                if cfg.rs_timing == "prior_close"
                else _compute_trailing_return(spy_adj_hist, cfg.rs_long_window)
            )

            candidates: list[tuple[str, float | None, float | None]] = []
            candidate_events: dict[str, dict[str, Any]] = {}
            for sym in tickers:
                sbar = stock_bars[sym].get(day)
                if sbar is None or (
                    fixed_close_policy
                    and (not math.isfinite(sbar.close) or sbar.close <= 0.0)
                ):
                    if fixed_close_policy:
                        bb_windows[sym].clear()
                        previous_lower.pop(sym, None)
                    continue
                prev_st_r20 = _compute_trailing_return(
                    stock_adj_hist[sym], cfg.rs_short_window
                )
                prev_st_r60 = _compute_trailing_return(
                    stock_adj_hist[sym], cfg.rs_long_window
                )
                stock_adj_hist[sym].append(sbar.adj_close)
                # Both new policies and legacy retain the same causal DD cycle.
                prev_ath = running_ath_close.get(sym)
                dd_event = False
                if prev_ath is None or sbar.close > prev_ath:
                    running_ath_close[sym] = sbar.close
                    episode_triggered[sym] = False
                elif not episode_triggered[sym] and sbar.close <= prev_ath * (
                    1.0 - cfg.drawdown_threshold
                ):
                    episode_triggered[sym] = True
                    dd_event = True
                kind = "DD" if dd_event else None
                if fixed_close_policy:
                    # BB requires consecutive valid calendar observations. A prior
                    # valid band and Close are necessary to establish a crossing.
                    hist = bb_windows[sym]
                    prev_close = hist[-1] if hist else None
                    prev_lower = previous_lower.get(sym)
                    hist.append(sbar.close)
                    if len(hist) > 20:
                        del hist[:-20]
                    lower = None
                    if len(hist) == 20:
                        sigma = statistics.pstdev(hist)
                        if sigma > 0.0:
                            lower = statistics.fmean(hist) - 2.0 * sigma
                    crossing = (
                        prev_close is not None
                        and prev_lower is not None
                        and lower is not None
                        and prev_close >= prev_lower
                        and sbar.close < lower
                    )
                    if lower is None:
                        previous_lower.pop(sym, None)
                    else:
                        previous_lower[sym] = lower
                    if (
                        kind is None
                        and cfg.close_signal_policy == "dd_bb_retrigger_window10"
                        and episode_triggered[sym]
                        and crossing
                        and sbar.close
                        <= running_ath_close[sym] * (1.0 - cfg.drawdown_threshold)
                    ):
                        kind = "R"
                    if kind is not None:
                        accepted = (
                            sym not in last_signal_index
                            or session_index - last_signal_index[sym] >= 10
                        )
                        event = {
                            "ticker": sym,
                            "signal_date": day.isoformat(),
                            "event_kind": kind,
                            "ath": running_ath_close[sym],
                            "close": sbar.close,
                            "lower_band": lower,
                            "disposition": "lockout" if not accepted else "candidate",
                        }
                        close_events.append(event)
                        if not accepted:
                            continue
                        # Consume the signal window before any portfolio or execution decision.
                        last_signal_index[sym] = session_index
                        if sym in positions:
                            event["disposition"] = "already_held"
                            continue
                        candidate_events[sym] = event
                if kind is not None and sym not in positions:
                    st_r20 = (
                        prev_st_r20
                        if cfg.rs_timing == "prior_close"
                        else _compute_trailing_return(
                            stock_adj_hist[sym], cfg.rs_short_window
                        )
                    )
                    st_r60 = (
                        prev_st_r60
                        if cfg.rs_timing == "prior_close"
                        else _compute_trailing_return(
                            stock_adj_hist[sym], cfg.rs_long_window
                        )
                    )
                    rs20 = (
                        st_r20 - spy_r20
                        if st_r20 is not None and spy_r20 is not None
                        else None
                    )
                    rs60 = (
                        st_r60 - spy_r60
                        if st_r60 is not None and spy_r60 is not None
                        else None
                    )
                    candidates.append((sym, rs20, rs60))

            # Sort by RS20 desc, RS60 desc, ticker asc (None treated as -inf)
            candidates.sort(
                key=lambda item: (
                    -(item[1] if item[1] is not None else float("-inf")),
                    -(item[2] if item[2] is not None else float("-inf")),
                    item[0],
                )
            )
            open_slots = max(0, cfg.max_positions - len(positions))
            selected = candidates[:open_slots]
            pending_entries = [(sym, day, r20, r60) for sym, r20, r60 in selected]
            if fixed_close_policy:
                for sym, _, _ in selected:
                    candidate_events[sym]["disposition"] = "selected"
                    pending_kinds[sym] = candidate_events[sym]["event_kind"]
                for sym, _, _ in candidates[open_slots:]:
                    candidate_events[sym]["disposition"] = "slot_limit"
                if session_index == len(calendar) - 1:
                    for sym, dec_date, _, _ in pending_entries:
                        close_executions.append(
                            {
                                "ticker": sym,
                                "signal_date": dec_date.isoformat(),
                                "execution_date": None,
                                "event_kind": pending_kinds[sym],
                                "status": "terminal_unfilled",
                            }
                        )

            dec_weights = {core_sym: max(0.0, 1.0 - w_stocks)}
            dec_reasons = {core_sym: "core_default"}
            for sym, _, _ in selected:
                dec_weights[sym] = cfg.position_weight
                dec_reasons[sym] = (
                    "bb_retrigger_signal_selected"
                    if fixed_close_policy and pending_kinds[sym] == "R"
                    else "drawdown_signal_selected"
                )
            for sym, _, _ in candidates[open_slots:]:
                dec_weights[sym] = 0.0
                dec_reasons[sym] = "discarded_slot_limit"

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{cfg.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=cfg.portfolio_id,
                    strategy_id=cfg.strategy_id,
                    decision_date=day,
                    target_weights=dec_weights,
                    reasons=dec_reasons,
                )
            )
            gross_exp = w_core + w_stocks
            snapshots.append(
                PortfolioSnapshot(
                    snapshot_id=f"{cfg.strategy_id}:{cfg.portfolio_id}:{day.isoformat()}",
                    portfolio_id=cfg.portfolio_id,
                    strategy_id=cfg.strategy_id,
                    session_date=day,
                    cash=cash,
                    collateral_reserved=0.0,
                    positions=pos_states,
                    gross_exposure=gross_exp,
                    net_exposure=gross_exp,
                    total_equity=total_equity,
                    turnover=session_turnover / total_equity
                    if total_equity > 0
                    else 0.0,
                    transaction_cost=session_cost,
                    currency=cfg.currency,
                    max_gross_exposure=1.0,
                    diagnostics={
                        "stock_slot_count": len(positions),
                        "stock_exposure": w_stocks,
                        "voo_exposure": w_core,
                        "candidate_count": len(candidates),
                        "selected_count": len(selected),
                        **(
                            {
                                "close_signal_events": close_events,
                                "close_signal_execution_outcomes": close_executions,
                            }
                            if fixed_close_policy
                            else {}
                        ),
                    },
                )
            )

        return PortfolioResultBatch(
            portfolio_id=cfg.portfolio_id,
            strategy_id=cfg.strategy_id,
            initial_capital=initial_capital,
            currency=cfg.currency,
            periods_per_year=cfg.periods_per_year,
            decisions=tuple(decisions),
            trades=tuple(trades),
            snapshots=tuple(snapshots),
            method_id="core_stock_rotation_bb_v01"
            if fixed_close_policy
            else "core_stock_rotation_v02",
            variant_id=(
                f"dd{round(cfg.drawdown_threshold * 100)}"
                f"_tp{round(cfg.take_profit_pct * 100)}"
                f"_sl{'none' if cfg.stop_loss_pct is None else round(cfg.stop_loss_pct * 100)}"
                f"_h{cfg.max_holding_days}"
                + (f"_{cfg.close_signal_policy}" if fixed_close_policy else "")
            ),
            assumptions={
                "core_symbol": core_sym,
                "benchmark_symbol": cfg.benchmark_symbol,
                "drawdown_threshold": cfg.drawdown_threshold,
                "take_profit_pct": cfg.take_profit_pct,
                "stop_loss_pct": cfg.stop_loss_pct,
                "max_holding_days": cfg.max_holding_days,
                "position_weight": cfg.position_weight,
                "max_positions": cfg.max_positions,
                "ranking": "RS20_desc_RS60_desc_ticker_asc_adj_close",
                "drawdown_price": "split_adjusted_close_running_ath",
                "execution_price": "split_adjusted_ohlc_t_plus_1_open",
                "same_bar_conflict": "stop_loss_first",
                "exit_sweep_timing": "exit_session_close_to_core",
                "dividend_mode": "reinvest_at_close_zero_cost",
                "apply_splits": False,
                "fee_bps": cfg.fee_bps,
                "sell_tax_bps": cfg.sell_tax_bps,
                "slippage_bps": cfg.slippage_bps,
                **(
                    {
                        "close_signal_policy": cfg.close_signal_policy,
                        "bb_window": 20,
                        "bb_sigma": 2,
                        "signal_lock_sessions": 10,
                    }
                    if fixed_close_policy
                    else {}
                ),
            },
        )

    def _required_cash_for_buy(self, target_notional: float) -> float:
        buy_rate = (self.cost.buy_fee_bps + self.cost.slippage_bps) / 10000.0
        required = target_notional * (1.0 + buy_rate)
        if target_notional * (self.cost.buy_fee_bps / 10000.0) < self.cost.min_fee:
            required = (
                target_notional * (1.0 + self.cost.slippage_bps / 10000.0)
                + self.cost.min_fee
            )
        return required

    def _run_intraday_limit_touch(
        self,
        *,
        calendar: tuple[date, ...],
        core_bars: Mapping[date, DailyBar],
        benchmark_bars: Mapping[date, DailyBar],
        stock_bars: Mapping[str, Mapping[date, DailyBar]],
        initial_capital: float,
    ) -> PortfolioResultBatch:
        """Execute causal CSR-ID V0.1 intraday drawdown limit-touch rotation (SP-077)."""
        cfg = self.config
        core_sym = cfg.core_symbol
        tickers = sorted(stock_bars.keys())

        core_qty = 0.0
        cash = initial_capital
        invested = False
        last_core_close: float | None = None
        last_stock_close: dict[str, float] = {}
        prev_close_equity = 0.0
        prev_close_w_stocks = 0.0

        positions: dict[str, _StockPosition] = {}
        running_ath_close: dict[str, float] = {}
        episode_triggered: dict[str, bool] = dict.fromkeys(tickers, False)

        trades: list[PortfolioTrade] = []
        decisions: list[PortfolioDecision] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        for idx, day in enumerate(calendar):
            session_turnover = 0.0
            session_cost = 0.0
            cbar = core_bars.get(day)
            cbar_valid = _is_valid_bar(cbar)

            # 0. Pre-market (strictly using information through T-1 close)
            held_at_open = set(positions.keys())
            open_slots = max(0, cfg.max_positions - len(positions))
            rs20_map: dict[str, float | None] = {}
            rs60_map: dict[str, float | None] = {}
            eligible: list[tuple[str, float | None, float | None]] = []

            if idx >= 1:
                end_idx = idx - 1
                if cfg.calendar_aligned_rs:
                    spy_r20 = _compute_calendar_aligned_return(
                        benchmark_bars, calendar, end_idx, cfg.rs_short_window
                    )
                    spy_r60 = _compute_calendar_aligned_return(
                        benchmark_bars, calendar, end_idx, cfg.rs_long_window
                    )
                else:
                    spy_hist = [
                        benchmark_bars[calendar[j]].adj_close
                        for j in range(end_idx + 1)
                        if calendar[j] in benchmark_bars
                    ]
                    spy_r20 = _compute_trailing_return(spy_hist, cfg.rs_short_window)
                    spy_r60 = _compute_trailing_return(spy_hist, cfg.rs_long_window)

                for sym in tickers:
                    if cfg.calendar_aligned_rs:
                        st_r20 = _compute_calendar_aligned_return(
                            stock_bars[sym], calendar, end_idx, cfg.rs_short_window
                        )
                        st_r60 = _compute_calendar_aligned_return(
                            stock_bars[sym], calendar, end_idx, cfg.rs_long_window
                        )
                    else:
                        st_hist = [
                            stock_bars[sym][calendar[j]].adj_close
                            for j in range(end_idx + 1)
                            if calendar[j] in stock_bars[sym]
                        ]
                        st_r20 = _compute_trailing_return(st_hist, cfg.rs_short_window)
                        st_r60 = _compute_trailing_return(st_hist, cfg.rs_long_window)

                    rs20 = (
                        st_r20 - spy_r20
                        if st_r20 is not None and spy_r20 is not None
                        else None
                    )
                    rs60 = (
                        st_r60 - spy_r60
                        if st_r60 is not None and spy_r60 is not None
                        else None
                    )
                    rs20_map[sym] = rs20
                    rs60_map[sym] = rs60

                    if sym in held_at_open or episode_triggered[sym]:
                        continue
                    if sym not in running_ath_close:
                        continue
                    if cfg.require_rs20_eligible and rs20 is None:
                        continue
                    eligible.append((sym, rs20, rs60))

                eligible.sort(
                    key=lambda item: (
                        -(item[1] if item[1] is not None else float("-inf")),
                        -(item[2] if item[2] is not None else float("-inf")),
                        item[0],
                    )
                )
            else:
                for sym in tickers:
                    rs20_map[sym] = None
                    rs60_map[sym] = None

            preselected = eligible[:open_slots]
            preselected_set = {sym for sym, _, _ in preselected}
            pre_market_core_weight = max(0.0, 1.0 - prev_close_w_stocks)
            preselected_limit_prices = {
                sym: running_ath_close[sym] * (1.0 - cfg.drawdown_threshold)
                for sym, _, _ in preselected
            }

            # 1. At Open: capture pre-trade holdings, then initial core ETF allocation
            pre_trade_core_qty = core_qty
            pre_trade_stock_qty = {sym: pos.quantity for sym, pos in positions.items()}
            if cbar_valid and cbar is not None and not invested:
                core_qty, cash, tn, tc, trade_seq = self._buy_core(
                    core_qty=core_qty,
                    cash=cash,
                    price=cbar.open,
                    day=day,
                    reason="initial_core_allocation",
                    apply_cost=True,
                    trades=trades,
                    trade_seq=trade_seq,
                    strategy_id=cfg.strategy_id,
                )
                session_turnover += tn
                session_cost += tc
                invested = True

            # Separate entry_cash from freed_exit_cash so same-day exit proceeds
            # can NEVER fund same-day entries (D04).
            entry_cash = cash
            freed_exit_cash = 0.0

            # 2. At Open: open-gap exits for carry-over positions
            for sym in sorted(positions):
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if not _is_valid_bar(sbar) or sbar is None:
                    continue
                if day > pos.entry_date:
                    gap_reason: str | None = None
                    if pos.sl_price is not None and sbar.open <= pos.sl_price:
                        gap_reason = "stop_loss_gap_open"
                    elif sbar.open >= pos.tp_price:
                        gap_reason = "take_profit_gap_open"
                    if gap_reason is not None:
                        proceeds, tn, tc, trade_seq = self._sell_stock(
                            pos=pos,
                            price=sbar.open,
                            day=day,
                            reason=gap_reason,
                            trades=trades,
                            trade_seq=trade_seq,
                            strategy_id=cfg.strategy_id,
                        )
                        freed_exit_cash += proceeds
                        session_turnover += tn
                        session_cost += tc
                        del positions[sym]

            # 3. F2 Pre-Funding at Open (no peeking at Low!)
            target_notional = (
                prev_close_equity * cfg.position_weight
                if prev_close_equity > 0.0
                else 0.0
            )
            req_per_slot = (
                self._required_cash_for_buy(target_notional)
                if target_notional > 0.0
                else 0.0
            )
            f2_sold_for_prefund = False
            f2_open_sell_cost = 0.0
            f2_reserved_remaining = 0.0
            f2_zero_fill_rt_cost = 0.0

            if (
                cfg.funding_mode == "prefunded_f2"
                and preselected
                and cbar_valid
                and cbar is not None
                and req_per_slot > 0.0
            ):
                total_needed = req_per_slot * len(preselected)
                if entry_cash + 1e-9 < total_needed:
                    shortfall = total_needed - entry_cash
                    before_qty = core_qty
                    core_qty, entry_cash, tn_c, tc_c, trade_seq = (
                        self._sell_core_for_cash(
                            needed_cash=shortfall,
                            core_qty=core_qty,
                            cash=entry_cash,
                            price=cbar.open,
                            day=day,
                            reason="prefund_f2_open",
                            trades=trades,
                            trade_seq=trade_seq,
                            strategy_id=cfg.strategy_id,
                        )
                    )
                    if core_qty < before_qty - 1e-12:
                        f2_sold_for_prefund = True
                        f2_open_sell_cost = tc_c
                    session_turnover += tn_c
                    session_cost += tc_c
                f2_reserved_remaining = min(entry_cash, total_needed)

            # 4. Evaluate pre-selected limit-touch fills and same-day post-entry exits
            filled_syms: set[str] = set()
            gap_ambiguity_syms: set[str] = set()
            insufficient_funds_syms: set[str] = set()
            invalid_preselected_syms: set[str] = set()
            preselected_no_touch = 0
            preselected_invalid_bar = 0
            tp_order_ambiguous = 0
            same_day_rt_count = 0
            daily_entry_notional = 0.0

            if (
                preselected
                and cbar_valid
                and cbar is not None
                and target_notional > 0.0
            ):
                open_touch_list: list[
                    tuple[str, float | None, float | None, DailyBar, float, bool]
                ] = []
                intraday_touch_list: list[
                    tuple[str, float | None, float | None, DailyBar, float, bool]
                ] = []
                for sym, rs20, rs60 in preselected:
                    sbar = stock_bars[sym].get(day)
                    if not _is_valid_bar(sbar) or sbar is None:
                        preselected_invalid_bar += 1
                        invalid_preselected_syms.add(sym)
                        continue
                    prev_ath = running_ath_close[sym]
                    limit_price = prev_ath * (1.0 - cfg.drawdown_threshold)
                    open_touch = sbar.open <= limit_price
                    intraday_touch = (not open_touch) and (sbar.low <= limit_price)
                    if not (open_touch or intraday_touch):
                        preselected_no_touch += 1
                        continue
                    if open_touch:
                        open_touch_list.append(
                            (sym, rs20, rs60, sbar, limit_price, True)
                        )
                    else:
                        intraday_touch_list.append(
                            (sym, rs20, rs60, sbar, limit_price, False)
                        )

                # Under conditional_f1, process known opening-gap touches before intraday
                # touches (each group preserving pre-market RS rank order).
                ordered_touches = (
                    open_touch_list + intraday_touch_list
                    if cfg.funding_mode == "conditional_f1"
                    else [
                        item
                        for sym, _, _ in preselected
                        for item in (open_touch_list + intraday_touch_list)
                        if item[0] == sym
                    ]
                )

                for sym, rs20, rs60, sbar, limit_price, open_touch in ordered_touches:
                    if open_touch and cfg.funding_mode == "prefunded_f2":
                        gap_ambiguity_syms.add(sym)
                        continue

                    fill_price = sbar.open if open_touch else limit_price
                    required_cash = req_per_slot

                    if cfg.funding_mode == "conditional_f1":
                        if open_touch:
                            voo_px = cbar.open
                        elif cfg.voo_funding_price == "low":
                            voo_px = cbar.low
                        elif cfg.voo_funding_price == "high":
                            voo_px = cbar.high
                        else:
                            voo_px = cbar.open

                        if entry_cash + 1e-9 < required_cash:
                            max_voo_proc = self._max_core_liquidation_proceeds(
                                core_qty, voo_px
                            )
                            if (
                                not cfg.allow_partial_allocation
                                and entry_cash + max_voo_proc + 1e-9 < required_cash
                            ):
                                insufficient_funds_syms.add(sym)
                                continue
                            shortfall = required_cash - entry_cash
                            core_qty, entry_cash, tn_c, tc_c, trade_seq = (
                                self._sell_core_for_cash(
                                    needed_cash=shortfall,
                                    core_qty=core_qty,
                                    cash=entry_cash,
                                    price=voo_px,
                                    day=day,
                                    reason=f"fund_entry_f1_{sym}",
                                    trades=trades,
                                    trade_seq=trade_seq,
                                    strategy_id=cfg.strategy_id,
                                )
                            )
                            session_turnover += tn_c
                            session_cost += tc_c

                    # Enforce full allocation + costs (no partial allocation when False)
                    if not cfg.allow_partial_allocation:
                        if entry_cash + 1e-9 < required_cash:
                            insufficient_funds_syms.add(sym)
                            continue
                        notional = target_notional
                    else:
                        max_buy_notional = self.cost.max_affordable_buy_notional(
                            entry_cash
                        )
                        notional = min(target_notional, max_buy_notional)
                        if notional <= 1e-9:
                            insufficient_funds_syms.add(sym)
                            continue

                    fee, tax, slip = self.cost.compute_trade_costs(notional, "buy")
                    total_spend = notional + fee + tax + slip
                    if total_spend > entry_cash + 1e-9:
                        insufficient_funds_syms.add(sym)
                        continue
                    entry_cash -= total_spend
                    if abs(entry_cash) < 1e-9:
                        entry_cash = 0.0
                    if cfg.funding_mode == "prefunded_f2":
                        f2_reserved_remaining = max(
                            0.0, f2_reserved_remaining - total_spend
                        )

                    qty = notional / fill_price
                    tp_price = fill_price * (1.0 + cfg.take_profit_pct)
                    sl_price = (
                        fill_price * (1.0 - cfg.stop_loss_pct)
                        if cfg.stop_loss_pct is not None
                        else None
                    )
                    pos = _StockPosition(
                        instrument=sym,
                        quantity=qty,
                        entry_price=fill_price,
                        entry_date=day,
                        entry_cost=fee + tax + slip,
                        tp_price=tp_price,
                        sl_price=sl_price,
                        holding_sessions=1,
                        entry_notional=notional,
                        rs20=rs20,
                        rs60=rs60,
                    )
                    positions[sym] = pos
                    filled_syms.add(sym)
                    daily_entry_notional += notional
                    trade_seq += 1
                    trades.append(
                        PortfolioTrade(
                            trade_id=f"{cfg.strategy_id}:{trade_seq}:{sym}:{day.isoformat()}",
                            portfolio_id=cfg.portfolio_id,
                            strategy_id=cfg.strategy_id,
                            instrument=sym,
                            decision_date=day,
                            execution_date=day,
                            side="buy",
                            quantity_delta=qty,
                            execution_price=fill_price,
                            notional=notional,
                            fee_amount=fee,
                            tax_amount=tax,
                            slippage_amount=slip,
                            reason=(
                                "drawdown_intraday_open_gap"
                                if open_touch
                                else "drawdown_intraday_limit_touch"
                            ),
                        )
                    )
                    session_turnover += notional
                    session_cost += fee + tax + slip

                    # Same-day exit evaluation strictly after entry
                    exit_price: float | None = None
                    exit_reason: str | None = None
                    hit_tp_h = sbar.high >= tp_price
                    hit_sl_l = sl_price is not None and sbar.low <= sl_price
                    if open_touch:
                        if cfg.intraday_path_mode == "ohlc":
                            if hit_tp_h:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_same_day_ohlc",
                                )
                            elif hit_sl_l:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_same_day_ohlc",
                                )
                        elif cfg.intraday_path_mode == "olhc":
                            if hit_sl_l:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_same_day_olhc",
                                )
                            elif hit_tp_h:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_same_day_olhc",
                                )
                        else:
                            if hit_sl_l and hit_tp_h:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_intraday_conflict",
                                )
                            elif hit_sl_l:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_intraday",
                                )
                            elif hit_tp_h:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_intraday",
                                )
                    else:
                        # Intraday fill at Limit (O > Limit >= L)
                        if cfg.intraday_path_mode == "conservative":
                            if sl_price is not None and sbar.close <= sl_price:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_same_day_close",
                                )
                            elif sbar.close >= tp_price:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_same_day_close",
                                )
                            elif hit_tp_h:
                                tp_order_ambiguous += 1
                        elif cfg.intraday_path_mode == "ohlc":
                            # H occurred before L (before entry); L and C are post-entry
                            if sl_price is not None and sbar.low <= sl_price:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_same_day_ohlc",
                                )
                            elif sbar.close >= tp_price:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_same_day_ohlc",
                                )
                        else:
                            # OLHC: L -> H -> C occurs after entry
                            if hit_sl_l:
                                exit_price, exit_reason = (
                                    sl_price,
                                    "stop_loss_same_day_olhc",
                                )
                            elif hit_tp_h:
                                exit_price, exit_reason = (
                                    tp_price,
                                    "take_profit_same_day_olhc",
                                )

                    if exit_price is not None and exit_reason is not None:
                        proceeds, tn_x, tc_x, trade_seq = self._sell_stock(
                            pos=pos,
                            price=exit_price,
                            day=day,
                            reason=exit_reason,
                            trades=trades,
                            trade_seq=trade_seq,
                            strategy_id=cfg.strategy_id,
                        )
                        freed_exit_cash += proceeds
                        session_turnover += tn_x
                        session_cost += tc_x
                        same_day_rt_count += 1
                        del positions[sym]

            # 5. Carry-over positions: increment holding day & check intraday exits
            for sym in sorted(positions):
                if sym in filled_syms:
                    continue
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if not _is_valid_bar(sbar) or sbar is None:
                    continue
                pos.holding_sessions += 1
                hit_tp = sbar.high >= pos.tp_price
                hit_sl = pos.sl_price is not None and sbar.low <= pos.sl_price
                exit_price = None
                exit_reason = None
                if cfg.intraday_path_mode == "ohlc":
                    if hit_tp:
                        exit_price, exit_reason = pos.tp_price, "take_profit_intraday"
                    elif hit_sl:
                        exit_price, exit_reason = pos.sl_price, "stop_loss_intraday"
                elif cfg.intraday_path_mode == "olhc":
                    if hit_sl:
                        exit_price, exit_reason = pos.sl_price, "stop_loss_intraday"
                    elif hit_tp:
                        exit_price, exit_reason = pos.tp_price, "take_profit_intraday"
                else:
                    if hit_sl and hit_tp:
                        exit_price, exit_reason = (
                            pos.sl_price,
                            "stop_loss_intraday_conflict",
                        )
                    elif hit_sl:
                        exit_price, exit_reason = pos.sl_price, "stop_loss_intraday"
                    elif hit_tp:
                        exit_price, exit_reason = pos.tp_price, "take_profit_intraday"
                if exit_price is not None and exit_reason is not None:
                    proceeds, tn_x, tc_x, trade_seq = self._sell_stock(
                        pos=pos,
                        price=exit_price,
                        day=day,
                        reason=exit_reason,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    freed_exit_cash += proceeds
                    session_turnover += tn_x
                    session_cost += tc_x
                    del positions[sym]

            # 6. At Close: time exit on holding day == max_holding_days
            for sym in sorted(positions):
                pos = positions[sym]
                sbar = stock_bars[sym].get(day)
                if not _is_valid_bar(sbar) or sbar is None:
                    continue
                if pos.holding_sessions >= cfg.max_holding_days:
                    proceeds, tn_x, tc_x, trade_seq = self._sell_stock(
                        pos=pos,
                        price=sbar.close,
                        day=day,
                        reason="max_holding_close",
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    freed_exit_cash += proceeds
                    session_turnover += tn_x
                    session_cost += tc_x
                    del positions[sym]

            # 7. At Close: sweep freed exit cash and unspent F2 pre-funded cash to VOO
            if cbar_valid and cbar is not None:
                if freed_exit_cash > 1e-12:
                    core_qty, rem_exit, tn_s, tc_s, trade_seq = self._buy_core(
                        core_qty=core_qty,
                        cash=freed_exit_cash,
                        price=cbar.close,
                        day=day,
                        reason="sweep_exit_proceeds_to_core",
                        apply_cost=True,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    freed_exit_cash = rem_exit
                    session_turnover += tn_s
                    session_cost += tc_s

                if cfg.funding_mode == "prefunded_f2" and f2_reserved_remaining > 1e-12:
                    to_buy_back = min(entry_cash, f2_reserved_remaining)
                    if to_buy_back > 1e-12:
                        core_qty, rem_back, tn_b, tc_b, trade_seq = self._buy_core(
                            core_qty=core_qty,
                            cash=to_buy_back,
                            price=cbar.close,
                            day=day,
                            reason="sweep_prefund_f2_close",
                            apply_cost=True,
                            trades=trades,
                            trade_seq=trade_seq,
                            strategy_id=cfg.strategy_id,
                        )
                        entry_cash = (entry_cash - to_buy_back) + rem_back
                        if abs(entry_cash) < 1e-9:
                            entry_cash = 0.0
                        session_turnover += tn_b
                        session_cost += tc_b
                        if f2_sold_for_prefund and not filled_syms:
                            f2_zero_fill_rt_cost = f2_open_sell_cost + tc_b

            cash = entry_cash + freed_exit_cash
            if abs(cash) < 1e-9:
                cash = 0.0

            # 8. At Close: ex-date dividends reinvested into Core ETF at Close (zero cost)
            if cbar_valid and cbar is not None:
                last_core_close = cbar.close
                div_total = 0.0
                if cfg.dividend_timing == "pre_trade_holdings":
                    if cbar.dividend > 0.0 and pre_trade_core_qty > 0.0:
                        div_total += pre_trade_core_qty * cbar.dividend
                    for sym, qty in pre_trade_stock_qty.items():
                        sbar = stock_bars[sym].get(day)
                        if sbar is not None and sbar.dividend > 0.0:
                            div_total += qty * sbar.dividend
                else:
                    if cbar.dividend > 0.0 and core_qty > 0.0:
                        div_total += core_qty * cbar.dividend
                    for sym, pos in positions.items():
                        sbar = stock_bars[sym].get(day)
                        if sbar is not None and sbar.dividend > 0.0:
                            div_total += pos.quantity * sbar.dividend
                if div_total > 0.0:
                    core_qty, rem, _, _, trade_seq = self._buy_core(
                        core_qty=core_qty,
                        cash=div_total,
                        price=cbar.close,
                        day=day,
                        reason="dividend_reinvest",
                        apply_cost=False,
                        trades=trades,
                        trade_seq=trade_seq,
                        strategy_id=cfg.strategy_id,
                    )
                    cash += rem

            # 9. Mark to market at Close
            core_val_px = (
                cbar.close if cbar_valid and cbar is not None else last_core_close
            )
            core_val = core_qty * core_val_px if core_val_px is not None else 0.0
            for sym in tickers:
                sbar = stock_bars[sym].get(day)
                if _is_valid_bar(sbar) and sbar is not None:
                    last_stock_close[sym] = sbar.close
            stock_val = sum(
                pos.quantity * last_stock_close.get(sym, pos.entry_price)
                for sym, pos in positions.items()
            )
            total_equity = cash + core_val + stock_val
            w_core = core_val / total_equity if total_equity > 0 else 0.0
            w_stocks = stock_val / total_equity if total_equity > 0 else 0.0
            w_cash = cash / total_equity if total_equity > 0 else 0.0
            prev_close_equity = total_equity
            prev_close_w_stocks = w_stocks

            # 10. Close-of-day intraday event reconciliation & ATH/episode update
            ev_total = 0
            ev_filled = 0
            ev_already_held = 0
            ev_rs_insufficient = 0
            ev_touched_not_selected = 0
            ev_gap_ambiguity = 0
            ev_insufficient_funds = 0
            ev_invalid_bar = 0
            extra_vs_close = 0

            for sym in tickers:
                sbar = stock_bars[sym].get(day)
                if sbar is None:
                    continue
                if not _is_valid_bar(sbar):
                    ev_invalid_bar += 1
                    continue
                prev_ath = running_ath_close.get(sym)
                if prev_ath is not None and not episode_triggered[sym]:
                    limit_price = prev_ath * (1.0 - cfg.drawdown_threshold)
                    if sbar.low <= limit_price:
                        ev_total += 1
                        if sbar.close > limit_price:
                            extra_vs_close += 1
                        if sym in held_at_open:
                            ev_already_held += 1
                        elif cfg.require_rs20_eligible and rs20_map[sym] is None:
                            ev_rs_insufficient += 1
                        elif sym not in preselected_set:
                            ev_touched_not_selected += 1
                        elif sym in filled_syms:
                            ev_filled += 1
                        elif sym in gap_ambiguity_syms:
                            ev_gap_ambiguity += 1
                        else:
                            ev_insufficient_funds += 1
                        episode_triggered[sym] = True
                if prev_ath is None or sbar.close > prev_ath:
                    running_ath_close[sym] = sbar.close
                    episode_triggered[sym] = False

            pos_states: dict[str, PositionState] = {
                core_sym: PositionState(
                    instrument=core_sym,
                    quantity=core_qty,
                    market_price=core_val_px,
                    target_weight=max(0.0, 1.0 - w_stocks),
                    actual_weight=w_core,
                    entry_price=None,
                    entry_date=None,
                    holding_sessions=0,
                )
            }
            for sym, pos in sorted(positions.items()):
                px = last_stock_close.get(sym, pos.entry_price)
                w_sym = (pos.quantity * px / total_equity) if total_equity > 0 else 0.0
                pos_states[sym] = PositionState(
                    instrument=sym,
                    quantity=pos.quantity,
                    market_price=px,
                    target_weight=cfg.position_weight,
                    actual_weight=w_sym,
                    entry_price=pos.entry_price,
                    entry_date=pos.entry_date,
                    holding_sessions=pos.holding_sessions,
                )

            # PortfolioDecision MUST contain strictly pre-market T-1 decision state (FINAL-02).
            dec_weights = {core_sym: pre_market_core_weight}
            dec_reasons = {core_sym: "core_default"}
            preselected_execution_outcomes: dict[str, str] = {}
            for sym, _, _ in preselected:
                dec_weights[sym] = cfg.position_weight
                dec_reasons[sym] = "preselected_limit_order"
                if sym in filled_syms:
                    preselected_execution_outcomes[sym] = "intraday_filled"
                elif sym in gap_ambiguity_syms:
                    preselected_execution_outcomes[sym] = (
                        "opening_gap_funding_ambiguity"
                    )
                elif sym in insufficient_funds_syms:
                    preselected_execution_outcomes[sym] = "insufficient_funds"
                elif sym in invalid_preselected_syms:
                    preselected_execution_outcomes[sym] = "preselected_invalid_bar"
                else:
                    preselected_execution_outcomes[sym] = "preselected_no_touch"

            decisions.append(
                PortfolioDecision(
                    decision_id=f"{cfg.strategy_id}:dec:{day.isoformat()}",
                    portfolio_id=cfg.portfolio_id,
                    strategy_id=cfg.strategy_id,
                    decision_date=day,
                    target_weights=dec_weights,
                    reasons=dec_reasons,
                )
            )
            gross_exp = w_core + w_stocks
            snapshots.append(
                PortfolioSnapshot(
                    snapshot_id=f"{cfg.strategy_id}:{cfg.portfolio_id}:{day.isoformat()}",
                    portfolio_id=cfg.portfolio_id,
                    strategy_id=cfg.strategy_id,
                    session_date=day,
                    cash=cash,
                    collateral_reserved=0.0,
                    positions=pos_states,
                    gross_exposure=gross_exp,
                    net_exposure=gross_exp,
                    total_equity=total_equity,
                    turnover=session_turnover / total_equity
                    if total_equity > 0
                    else 0.0,
                    transaction_cost=session_cost,
                    currency=cfg.currency,
                    max_gross_exposure=1.0,
                    diagnostics={
                        "stock_slot_count": len(positions),
                        "stock_exposure": w_stocks,
                        "voo_exposure": w_core,
                        "cash_ratio": w_cash,
                        "candidate_count": len(eligible),
                        "selected_count": len(preselected),
                        "decision_cutoff": "pre_market_t_minus_1_close",
                        "preselected_limit_prices": preselected_limit_prices,
                        "preselected_execution_outcomes": preselected_execution_outcomes,
                        "intraday_events_total": ev_total,
                        "intraday_events_filled": ev_filled,
                        "intraday_events_already_held": ev_already_held,
                        "intraday_events_rs_insufficient": ev_rs_insufficient,
                        "intraday_events_touched_not_selected": ev_touched_not_selected,
                        "opening_gap_funding_ambiguity": ev_gap_ambiguity,
                        "intraday_events_insufficient_funds": ev_insufficient_funds,
                        "invalid_bar_events": ev_invalid_bar,
                        "extra_vs_close_signal_events": extra_vs_close,
                        "preselected_no_touch": preselected_no_touch,
                        "preselected_invalid_bar": preselected_invalid_bar,
                        "tp_order_ambiguous_count": tp_order_ambiguous,
                        "same_day_round_trip_count": same_day_rt_count,
                        "daily_stock_entry_notional": daily_entry_notional,
                        "f2_zero_fill_round_trip_cost": f2_zero_fill_rt_cost,
                    },
                )
            )

        return PortfolioResultBatch(
            portfolio_id=cfg.portfolio_id,
            strategy_id=cfg.strategy_id,
            initial_capital=initial_capital,
            currency=cfg.currency,
            periods_per_year=cfg.periods_per_year,
            decisions=tuple(decisions),
            trades=tuple(trades),
            snapshots=tuple(snapshots),
            method_id="core_stock_rotation_intraday_v01",
            variant_id=(
                f"{cfg.funding_mode}_{cfg.intraday_path_mode}_voo{cfg.voo_funding_price}"
                f"_dd{round(cfg.drawdown_threshold * 100)}"
                f"_tp{round(cfg.take_profit_pct * 100)}"
                f"_sl{'none' if cfg.stop_loss_pct is None else round(cfg.stop_loss_pct * 100)}"
                f"_h{cfg.max_holding_days}"
            ),
            assumptions={
                "core_symbol": core_sym,
                "benchmark_symbol": cfg.benchmark_symbol,
                "entry_mode": cfg.entry_mode,
                "rs_timing": cfg.rs_timing,
                "funding_mode": cfg.funding_mode,
                "voo_funding_price": cfg.voo_funding_price,
                "intraday_path_mode": cfg.intraday_path_mode,
                "require_rs20_eligible": cfg.require_rs20_eligible,
                "allow_partial_allocation": cfg.allow_partial_allocation,
                "sizing_basis": cfg.sizing_basis,
                "calendar_aligned_rs": cfg.calendar_aligned_rs,
                "drawdown_threshold": cfg.drawdown_threshold,
                "take_profit_pct": cfg.take_profit_pct,
                "stop_loss_pct": cfg.stop_loss_pct,
                "max_holding_days": cfg.max_holding_days,
                "position_weight": cfg.position_weight,
                "max_positions": cfg.max_positions,
                "exit_sweep_timing": "exit_session_close_to_core",
                "dividend_mode": "reinvest_at_close_zero_cost",
                "apply_splits": False,
                "fee_bps": cfg.fee_bps,
                "sell_tax_bps": cfg.sell_tax_bps,
                "slippage_bps": cfg.slippage_bps,
            },
        )
