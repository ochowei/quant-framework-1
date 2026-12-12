"""Independent multi-asset portfolio performance evaluation (I09)."""

from __future__ import annotations

import math
import statistics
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


class PortfolioEvaluator:
    """Evaluate PortfolioResultBatch from simulated fills and equity without altering decisions."""

    def __init__(self, *, risk_free_rate: float = 0.0):
        self.risk_free_rate = _finite(risk_free_rate, "risk_free_rate")
        if self.risk_free_rate <= -1.0:
            raise ContractValidationError("risk_free_rate must be greater than -1")

    def equity_curve(self, result: PortfolioResultBatch) -> list[dict[str, Any]]:
        """Extract a validated equity and drawdown curve from simulated portfolio snapshots."""
        snapshots = result.snapshots
        if not snapshots:
            raise ContractValidationError("portfolio result has no snapshots")
        capital = result.initial_capital
        peak = capital
        curve: list[dict[str, Any]] = []
        previous_equity: float | None = None
        previous_date = None

        for snap in snapshots:
            if previous_date is not None and snap.session_date <= previous_date:
                raise ContractValidationError(
                    "portfolio snapshot dates must be strictly ascending"
                )
            if snap.total_equity < 0 or not math.isfinite(snap.total_equity):
                raise ContractValidationError(
                    "portfolio total_equity must be finite and nonnegative"
                )
            period_return = (
                (snap.total_equity / previous_equity - 1.0)
                if previous_equity is not None and previous_equity > 0
                else None
            )
            peak = max(peak, snap.total_equity)
            drawdown = snap.total_equity / peak - 1.0 if peak > 0 else 0.0
            curve.append(
                {
                    "session": snap.session_date.isoformat(),
                    "cash": snap.cash,
                    "collateral_reserved": snap.collateral_reserved,
                    "total_equity": snap.total_equity,
                    "period_return": period_return,
                    "drawdown": drawdown,
                    "gross_exposure": snap.gross_exposure,
                    "net_exposure": snap.net_exposure,
                    "turnover": snap.turnover,
                    "transaction_cost": snap.transaction_cost,
                }
            )
            previous_equity = snap.total_equity
            previous_date = snap.session_date
        return curve

    def evaluate(self, result: PortfolioResultBatch) -> Metrics:
        """Compute attributed portfolio metrics using the portfolio's declared annualization."""
        curve = self.equity_curve(result)
        snapshots = result.snapshots
        capital = result.initial_capital
        final_equity = snapshots[-1].total_equity
        total_return = final_equity / capital - 1.0

        start_date = snapshots[0].session_date
        end_date = snapshots[-1].session_date
        elapsed_days = (end_date - start_date).days
        years = elapsed_days / 365.25
        cagr = (
            (final_equity / capital) ** (1.0 / years) - 1.0
            if years > 0 and final_equity >= 0
            else None
        )
        mdd = min(row["drawdown"] for row in curve)

        returns = [
            row["period_return"]
            for row in curve[1:]
            if row["period_return"] is not None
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
        calmar = cagr / abs(mdd) if cagr is not None and mdd < 0 else None

        gross_exposures = [s.gross_exposure for s in snapshots]
        net_exposures = [s.net_exposure for s in snapshots]
        trade_count = len(result.trades)
        turnover = sum(s.turnover for s in snapshots)
        total_cost = sum(t.fee_amount + t.slippage_amount for t in result.trades)

        window_id = f"{start_date.isoformat()}/{end_date.isoformat()}"
        values: dict[str, float | int | None] = {
            "initial_capital": capital,
            "final_equity": final_equity,
            "total_return": total_return,
            "cagr": cagr,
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
        strat_window = (
            strategy_result.snapshots[0].session_date,
            strategy_result.snapshots[-1].session_date,
        )
        base_window = (
            baseline_result.snapshots[0].session_date,
            baseline_result.snapshots[-1].session_date,
        )
        if strat_window != base_window:
            raise ContractValidationError(
                f"cannot compare portfolios over different windows: "
                f"{strat_window} vs {base_window}"
            )

        strat_map = {m.name: m.value for m in self.evaluate(strategy_result).items}
        base_map = {m.name: m.value for m in self.evaluate(baseline_result).items}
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
            )
        )
