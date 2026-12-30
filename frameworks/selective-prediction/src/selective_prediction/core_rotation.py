"""Core ETF + Selective Stock Rotation V0.2 portfolio strategy (SP-075)."""

from __future__ import annotations

import math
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
        core_sym = cfg.core_symbol
        tickers = sorted(stock_bars.keys())

        core_qty = 0.0
        cash = initial_capital
        invested = False
        last_core_close: float | None = None
        last_stock_close: dict[str, float] = {}

        positions: dict[str, _StockPosition] = {}
        pending_entries: list[tuple[str, date, float | None, float | None]] = []

        # Causal state for drawdown episodes and RS calculation
        running_ath_close: dict[str, float] = {}
        episode_triggered: dict[str, bool] = dict.fromkeys(tickers, False)
        stock_adj_hist: dict[str, list[float]] = {t: [] for t in tickers}
        spy_adj_hist: list[float] = []

        trades: list[PortfolioTrade] = []
        decisions: list[PortfolioDecision] = []
        snapshots: list[PortfolioSnapshot] = []
        trade_seq = 0

        for day in calendar:
            session_turnover = 0.0
            session_cost = 0.0
            sweep_proceeds = 0.0
            cbar = core_bars.get(day)
            bbar = benchmark_bars.get(day)

            # 0. Initial core ETF investment on first available core bar Open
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
                        break
                    if sym in positions:
                        continue
                    sbar = stock_bars[sym].get(day)
                    if sbar is None or sbar.open <= 0.0:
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
                        continue
                    fee, tax, slip = self.cost.compute_trade_costs(notional, "buy")
                    if notional + fee + tax + slip > cash + 1e-9:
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
                            reason="drawdown_signal_entry",
                        )
                    )
                    session_turnover += notional
                    session_cost += fee + tax + slip
            pending_entries = []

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
            if bbar is not None:
                spy_adj_hist.append(bbar.adj_close)
            spy_r20 = _compute_trailing_return(spy_adj_hist, cfg.rs_short_window)
            spy_r60 = _compute_trailing_return(spy_adj_hist, cfg.rs_long_window)

            candidates: list[tuple[str, float | None, float | None]] = []
            for sym in tickers:
                sbar = stock_bars[sym].get(day)
                if sbar is None:
                    continue
                stock_adj_hist[sym].append(sbar.adj_close)
                prev_ath = running_ath_close.get(sym)
                if prev_ath is None or sbar.close > prev_ath:
                    running_ath_close[sym] = sbar.close
                    episode_triggered[sym] = False
                elif not episode_triggered[sym] and sbar.close <= prev_ath * (
                    1.0 - cfg.drawdown_threshold
                ):
                    episode_triggered[sym] = True
                    if sym not in positions:
                        st_r20 = _compute_trailing_return(
                            stock_adj_hist[sym], cfg.rs_short_window
                        )
                        st_r60 = _compute_trailing_return(
                            stock_adj_hist[sym], cfg.rs_long_window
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

            dec_weights = {core_sym: max(0.0, 1.0 - w_stocks)}
            dec_reasons = {core_sym: "core_default"}
            for sym, _, _ in selected:
                dec_weights[sym] = cfg.position_weight
                dec_reasons[sym] = "drawdown_signal_selected"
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
            method_id="core_stock_rotation_v02",
            variant_id=(
                f"dd{round(cfg.drawdown_threshold * 100)}"
                f"_tp{round(cfg.take_profit_pct * 100)}"
                f"_sl{'none' if cfg.stop_loss_pct is None else round(cfg.stop_loss_pct * 100)}"
                f"_h{cfg.max_holding_days}"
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
            },
        )
