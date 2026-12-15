"""Independent multi-asset portfolio performance evaluation (I09)."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date
from typing import Any

from .contracts import ContractValidationError, Metric, Metrics
from .portfolio_contracts import PortfolioResultBatch


def _finite(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(f"{field} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ContractValidationError(f"{field} must be finite")
    return result


def _compute_xirr(
    cash_flows: list[tuple[date, float]],
) -> float | None:
    """Compute annualized Money-Weighted Return (XIRR) via bracketed bisection."""
    if len(cash_flows) < 2:
        return None
    grouped: dict[date, float] = defaultdict(float)
    for d, amt in cash_flows:
        grouped[d] += amt
    ordered = sorted((d, amt) for d, amt in grouped.items() if abs(amt) > 1e-12)
    if len(ordered) < 2:
        return None
    d0 = ordered[0][0]
    d_last = ordered[-1][0]
    if (d_last - d0).days <= 0:
        return None
    has_neg = any(amt < 0 for _, amt in ordered)
    has_pos = any(amt > 0 for _, amt in ordered)
    if not (has_neg and has_pos):
        return None

    times = [((d - d0).days / 365.25, amt) for d, amt in ordered]

    def _npv(rate: float) -> float:
        base = 1.0 + rate
        if base <= 0.0:
            return float("inf")
        total = 0.0
        for t, amt in times:
            total += amt / (base**t)
        return total

    low = -0.9999
    high = 10.0
    f_low = _npv(low)
    f_high = _npv(high)
    expand = 0
    while f_low * f_high > 0 and expand < 20:
        high *= 2.0
        f_high = _npv(high)
        expand += 1
    if not (math.isfinite(f_low) and math.isfinite(f_high)) or f_low * f_high > 0:
        return None

    for _ in range(120):
        mid = 0.5 * (low + high)
        f_mid = _npv(mid)
        if not math.isfinite(f_mid):
            return None
        if abs(f_mid) < 1e-10 or (high - low) < 1e-10:
            return mid
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid
    return 0.5 * (low + high)


class PortfolioEvaluator:
    """Evaluate PortfolioResultBatch from simulated fills and equity without altering decisions."""

    def __init__(self, *, risk_free_rate: float = 0.0):
        self.risk_free_rate = _finite(risk_free_rate, "risk_free_rate")
        if self.risk_free_rate <= -1.0:
            raise ContractValidationError("risk_free_rate must be greater than -1")

    def _slice_period(
        self,
        result: PortfolioResultBatch,
        period_start: date | None,
        period_end: date | None,
    ) -> tuple[tuple[Any, ...], Any | None]:
        """Validate snapshots and return (period_snapshots, immediately_preceding_snapshot)."""
        snapshots = result.snapshots
        if not snapshots:
            raise ContractValidationError("portfolio result has no snapshots")
        previous_date: date | None = None
        for snap in snapshots:
            if previous_date is not None and snap.session_date <= previous_date:
                raise ContractValidationError(
                    "portfolio snapshot dates must be strictly ascending"
                )
            if snap.total_equity < 0 or not math.isfinite(snap.total_equity):
                raise ContractValidationError(
                    "portfolio total_equity must be finite and nonnegative"
                )
            previous_date = snap.session_date

        if (period_start is None) != (period_end is None):
            raise ContractValidationError(
                "period_start and period_end must be supplied together"
            )
        if period_start is None or period_end is None:
            return snapshots, None
        if period_start > period_end:
            raise ContractValidationError("period_start must not follow period_end")

        sub = tuple(
            s for s in snapshots if period_start <= s.session_date <= period_end
        )
        if not sub:
            raise ContractValidationError(
                f"no portfolio snapshots fall within period "
                f"[{period_start.isoformat()}, {period_end.isoformat()}]"
            )
        prior = [s for s in snapshots if s.session_date < sub[0].session_date]
        return sub, (prior[-1] if prior else None)

    def equity_curve(
        self,
        result: PortfolioResultBatch,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[dict[str, Any]]:
        """Extract a validated, cash-flow-aware equity and drawdown curve for full or sub-period."""
        snapshots, prior_snapshot = self._slice_period(result, period_start, period_end)
        peak_wealth = 1.0
        wealth_index = 1.0
        curve: list[dict[str, Any]] = []
        previous_equity: float | None = (
            prior_snapshot.total_equity if prior_snapshot is not None else None
        )

        for idx, snap in enumerate(snapshots):
            cf = snap.external_cash_flow
            if idx == 0 and prior_snapshot is None:
                period_return = None
                denom0 = result.initial_capital + cf
                if denom0 > 0:
                    wealth_index = snap.total_equity / denom0
            else:
                denom = (previous_equity + cf) if previous_equity is not None else None
                if denom is not None and denom > 0:
                    period_return = snap.total_equity / denom - 1.0
                    wealth_index *= 1.0 + period_return
                else:
                    period_return = None

            peak_wealth = max(peak_wealth, wealth_index)
            drawdown = wealth_index / peak_wealth - 1.0 if peak_wealth > 0 else 0.0
            curve.append(
                {
                    "session": snap.session_date.isoformat(),
                    "cash": snap.cash,
                    "collateral_reserved": snap.collateral_reserved,
                    "external_cash_flow": cf,
                    "total_equity": snap.total_equity,
                    "wealth_index": wealth_index,
                    "period_return": period_return,
                    "drawdown": drawdown,
                    "gross_exposure": snap.gross_exposure,
                    "net_exposure": snap.net_exposure,
                    "turnover": snap.turnover,
                    "transaction_cost": snap.transaction_cost,
                }
            )
            previous_equity = snap.total_equity
        return curve

    def evaluate(
        self,
        result: PortfolioResultBatch,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> Metrics:
        """Compute attributed portfolio metrics for the full simulation or a specified period."""
        snapshots, prior_snapshot = self._slice_period(result, period_start, period_end)
        curve = self.equity_curve(
            result, period_start=period_start, period_end=period_end
        )
        starting_equity = (
            prior_snapshot.total_equity
            if prior_snapshot is not None
            else result.initial_capital
        )
        has_cash_flows = any(abs(s.external_cash_flow) > 1e-12 for s in snapshots)
        total_cf = sum(s.external_cash_flow for s in snapshots)
        total_invested = starting_equity + total_cf
        final_equity = snapshots[-1].total_equity
        investment_pnl = final_equity - total_invested
        twr = curve[-1]["wealth_index"] - 1.0

        start_date = snapshots[0].session_date
        end_date = snapshots[-1].session_date
        anchor_date = (
            prior_snapshot.session_date if prior_snapshot is not None else start_date
        )
        elapsed_days = (end_date - anchor_date).days
        years = elapsed_days / 365.25
        annualized_twr = (
            (1.0 + twr) ** (1.0 / years) - 1.0
            if years > 0 and (1.0 + twr) > 0
            else None
        )
        if has_cash_flows:
            total_return: float | None = twr
            cagr: float | None = annualized_twr
        else:
            total_return = (
                final_equity / starting_equity - 1.0 if starting_equity > 0 else None
            )
            cagr = (
                (final_equity / starting_equity) ** (1.0 / years) - 1.0
                if years > 0 and starting_equity > 0 and final_equity >= 0
                else None
            )
        mdd = min(row["drawdown"] for row in curve)

        cf_events: list[tuple[date, float]] = [(anchor_date, -starting_equity)]
        for snap in snapshots:
            if abs(snap.external_cash_flow) > 1e-12:
                cf_events.append((snap.session_date, -snap.external_cash_flow))
        cf_events.append((end_date, final_equity))
        xirr = _compute_xirr(cf_events)

        returns = [
            row["period_return"] for row in curve if row["period_return"] is not None
        ]
        periods_per_year = result.periods_per_year
        period_rf = (1.0 + self.risk_free_rate) ** (1.0 / periods_per_year) - 1.0
        vol = statistics.stdev(returns) if len(returns) > 1 else None
        ann_vol = vol * math.sqrt(periods_per_year) if vol is not None else None
        sharpe = (
            (statistics.mean(returns) - period_rf) / vol * math.sqrt(periods_per_year)
            if vol is not None and vol > 0
            else None
        )
        calmar_num = annualized_twr if has_cash_flows else cagr
        calmar = calmar_num / abs(mdd) if calmar_num is not None and mdd < 0 else None

        gross_exposures = [s.gross_exposure for s in snapshots]
        net_exposures = [s.net_exposure for s in snapshots]
        if period_start is not None and period_end is not None:
            period_trades = tuple(
                t
                for t in result.trades
                if period_start <= t.execution_date <= period_end
            )
        else:
            period_trades = result.trades
        trade_count = len(period_trades)
        turnover = sum(s.turnover for s in snapshots)
        total_cost = sum(
            t.fee_amount + t.tax_amount + t.slippage_amount for t in period_trades
        )

        window_id = f"{start_date.isoformat()}/{end_date.isoformat()}"
        values: dict[str, float | int | None] = {
            "initial_capital": starting_equity,
            "starting_equity": starting_equity,
            "external_cash_flow": total_cf,
            "total_invested_capital": total_invested,
            "final_equity": final_equity,
            "investment_pnl": investment_pnl,
            "total_return": total_return,
            "twr": twr,
            "cagr": cagr,
            "annualized_twr": annualized_twr,
            "xirr": xirr,
            "mdd": mdd,
            "annualized_volatility": ann_vol,
            "sharpe": sharpe,
            "calmar": calmar,
            "session_count": len(snapshots),
            "trade_count": trade_count,
            "turnover": turnover,
            "total_transaction_cost": total_cost,
            "mean_gross_exposure": statistics.mean(gross_exposures),
            "max_gross_exposure": max(gross_exposures),
            "mean_net_exposure": statistics.mean(net_exposures),
            "min_net_exposure": min(net_exposures),
            "max_net_exposure": max(net_exposures),
        }
        return Metrics(
            tuple(
                Metric(
                    name=name,
                    value=float(value) if value is not None else None,
                    method_id=result.method_id,
                    variant_id=result.variant_id,
                    strategy_id=result.strategy_id,
                    portfolio_id=result.portfolio_id,
                    window_id=window_id,
                )
                for name, value in values.items()
            )
        )

    def compare_baseline(
        self,
        strategy_result: PortfolioResultBatch,
        baseline_result: PortfolioResultBatch,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> Metrics:
        """Compare a portfolio strategy against a compatible baseline over the same window."""
        if not strategy_result.snapshots or not baseline_result.snapshots:
            raise ContractValidationError("both results must contain snapshots")
        if strategy_result.currency != baseline_result.currency:
            raise ContractValidationError(
                f"cannot compare portfolios with different currency: "
                f"{strategy_result.currency!r} vs {baseline_result.currency!r}"
            )
        if not math.isclose(
            strategy_result.initial_capital,
            baseline_result.initial_capital,
            rel_tol=1e-9,
            abs_tol=1e-9,
        ):
            raise ContractValidationError(
                "cannot compare portfolios with different initial_capital"
            )
        if strategy_result.periods_per_year != baseline_result.periods_per_year:
            raise ContractValidationError(
                f"cannot compare portfolios with different periods_per_year: "
                f"{strategy_result.periods_per_year} vs {baseline_result.periods_per_year}"
            )
        strat_sub, _ = self._slice_period(strategy_result, period_start, period_end)
        base_sub, _ = self._slice_period(baseline_result, period_start, period_end)
        strat_window = (
            strat_sub[0].session_date,
            strat_sub[-1].session_date,
        )
        base_window = (
            base_sub[0].session_date,
            base_sub[-1].session_date,
        )
        if strat_window != base_window:
            raise ContractValidationError(
                f"cannot compare portfolios over different windows: "
                f"{strat_window} vs {base_window}"
            )
        strat_cfs = [
            (s.session_date, s.external_cash_flow)
            for s in strat_sub
            if abs(s.external_cash_flow) > 1e-12
        ]
        base_cfs = [
            (s.session_date, s.external_cash_flow)
            for s in base_sub
            if abs(s.external_cash_flow) > 1e-12
        ]
        if len(strat_cfs) != len(base_cfs) or any(
            d1 != d2 or not math.isclose(a1, a2, rel_tol=1e-9, abs_tol=1e-9)
            for (d1, a1), (d2, a2) in zip(strat_cfs, base_cfs, strict=True)
        ):
            raise ContractValidationError(
                "cannot compare portfolios with different external cash flow schedules"
            )

        strat_map = {
            m.name: m.value
            for m in self.evaluate(
                strategy_result, period_start=period_start, period_end=period_end
            ).items
        }
        base_map = {
            m.name: m.value
            for m in self.evaluate(
                baseline_result, period_start=period_start, period_end=period_end
            ).items
        }
        excess_return = (
            strat_map["total_return"] - base_map["total_return"]
            if strat_map["total_return"] is not None
            and base_map["total_return"] is not None
            else None
        )
        excess_cagr = (
            strat_map["cagr"] - base_map["cagr"]
            if strat_map["cagr"] is not None and base_map["cagr"] is not None
            else None
        )
        excess_twr = (
            strat_map["twr"] - base_map["twr"]
            if strat_map["twr"] is not None and base_map["twr"] is not None
            else None
        )
        excess_ann_twr = (
            strat_map["annualized_twr"] - base_map["annualized_twr"]
            if strat_map["annualized_twr"] is not None
            and base_map["annualized_twr"] is not None
            else None
        )
        window_id = f"{strat_window[0].isoformat()}/{strat_window[1].isoformat()}"
        cohort = f"vs_{baseline_result.strategy_id}"
        return Metrics(
            (
                Metric(
                    name="excess_return",
                    value=excess_return,
                    method_id=strategy_result.method_id,
                    variant_id=strategy_result.variant_id,
                    strategy_id=strategy_result.strategy_id,
                    portfolio_id=strategy_result.portfolio_id,
                    cohort_id=cohort,
                    window_id=window_id,
                ),
                Metric(
                    name="excess_cagr",
                    value=excess_cagr,
                    method_id=strategy_result.method_id,
                    variant_id=strategy_result.variant_id,
                    strategy_id=strategy_result.strategy_id,
                    portfolio_id=strategy_result.portfolio_id,
                    cohort_id=cohort,
                    window_id=window_id,
                ),
                Metric(
                    name="excess_twr",
                    value=excess_twr,
                    method_id=strategy_result.method_id,
                    variant_id=strategy_result.variant_id,
                    strategy_id=strategy_result.strategy_id,
                    portfolio_id=strategy_result.portfolio_id,
                    cohort_id=cohort,
                    window_id=window_id,
                ),
                Metric(
                    name="excess_annualized_twr",
                    value=excess_ann_twr,
                    method_id=strategy_result.method_id,
                    variant_id=strategy_result.variant_id,
                    strategy_id=strategy_result.strategy_id,
                    portfolio_id=strategy_result.portfolio_id,
                    cohort_id=cohort,
                    window_id=window_id,
                ),
            )
        )
