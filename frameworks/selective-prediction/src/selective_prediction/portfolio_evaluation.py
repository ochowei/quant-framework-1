"""Independent evaluation of auditable portfolio NAV and trade records."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping
from datetime import UTC

from .contracts import (
    ContractValidationError,
    Metric,
    Metrics,
    PortfolioStrategyResultBatch,
)
from .interfaces import StrategyEvaluator

_COMPARABLE_ASSUMPTIONS = (
    "commission_bps",
    "slippage_bps",
    "short_borrow_bps_per_session",
    "short_distribution_bps_per_session",
    "cash_return_bps_per_session",
)


def _same_number(left: object, right: object) -> bool:
    return (
        isinstance(left, (float, int))
        and not isinstance(left, bool)
        and isinstance(right, (float, int))
        and not isinstance(right, bool)
        and math.isclose(float(left), float(right), rel_tol=1e-12, abs_tol=1e-12)
    )


class PortfolioStrategyEvaluator(StrategyEvaluator):
    """Calculate NAV metrics without mixing prediction-method evaluation."""

    def __init__(self, *, periods_per_year: float, risk_free_rate: float = 0.0):
        self.periods_per_year = float(periods_per_year)
        self.risk_free_rate = float(risk_free_rate)
        if (
            isinstance(periods_per_year, bool)
            or not math.isfinite(self.periods_per_year)
            or self.periods_per_year <= 0
        ):
            raise ContractValidationError("periods_per_year must be positive")
        if (
            isinstance(risk_free_rate, bool)
            or not math.isfinite(self.risk_free_rate)
            or self.risk_free_rate <= -1
        ):
            raise ContractValidationError("risk_free_rate must be finite and above -1")

    @staticmethod
    def _validate_results(results: PortfolioStrategyResultBatch) -> None:
        if not isinstance(results, PortfolioStrategyResultBatch):
            raise ContractValidationError(
                "results must be PortfolioStrategyResultBatch"
            )
        if len(results.results) < 2:
            raise ContractValidationError(
                "at least two portfolio valuation timestamps are required"
            )
        if any(
            left.decision_time >= right.decision_time
            for left, right in zip(results.results, results.results[1:], strict=False)
        ):
            raise ContractValidationError(
                "portfolio result timeline must be strictly increasing"
            )

    @staticmethod
    def _initial_capital(results: PortfolioStrategyResultBatch) -> float:
        assumptions = results.assumptions
        if not isinstance(assumptions, Mapping):
            raise ContractValidationError(
                "portfolio results must record initial capital assumptions"
            )
        initial = assumptions.get("initial_capital")
        if (
            isinstance(initial, bool)
            or not isinstance(initial, (float, int))
            or not math.isfinite(initial)
            or initial <= 0
        ):
            raise ContractValidationError(
                "portfolio results must record positive initial_capital"
            )
        return float(initial)

    @classmethod
    def _validate_comparable(
        cls,
        strategy: PortfolioStrategyResultBatch,
        baseline: PortfolioStrategyResultBatch,
    ) -> None:
        cls._validate_results(baseline)
        if strategy.portfolio_id != baseline.portfolio_id:
            raise ContractValidationError("benchmark portfolio_id must match")
        if strategy.currency != baseline.currency:
            raise ContractValidationError("benchmark currency must match")
        strategy_timeline = tuple(
            row.decision_time.astimezone(UTC) for row in strategy.results
        )
        baseline_timeline = tuple(
            row.decision_time.astimezone(UTC) for row in baseline.results
        )
        if strategy_timeline != baseline_timeline:
            raise ContractValidationError("benchmark timeline must match exactly")
        if not _same_number(
            cls._initial_capital(strategy), cls._initial_capital(baseline)
        ):
            raise ContractValidationError("benchmark initial capital must match")
        for name in _COMPARABLE_ASSUMPTIONS:
            active = strategy.assumptions.get(name) if strategy.assumptions else None
            passive = baseline.assumptions.get(name) if baseline.assumptions else None
            if active is None or passive is None or not _same_number(active, passive):
                raise ContractValidationError(
                    f"benchmark assumptions must match for {name}"
                )

    def evaluate(
        self,
        results: PortfolioStrategyResultBatch,
        *,
        baseline: PortfolioStrategyResultBatch | None = None,
    ) -> Metrics:
        self._validate_results(results)
        if baseline is not None:
            self._validate_comparable(results, baseline)
        initial_capital = self._initial_capital(results)
        rows = results.results
        navs = [row.nav for row in rows]
        if any(not math.isfinite(nav) or nav <= 0 for nav in navs):
            raise ContractValidationError("portfolio NAV observations must be positive")
        elapsed_seconds = (
            rows[-1].decision_time - rows[0].decision_time
        ).total_seconds()
        elapsed_years = elapsed_seconds / (365.25 * 24 * 60 * 60)
        returns = [navs[index] / navs[index - 1] - 1 for index in range(1, len(navs))]
        sample_volatility = statistics.stdev(returns) if len(returns) > 1 else None
        cagr = (
            (navs[-1] / initial_capital) ** (1 / elapsed_years) - 1
            if elapsed_years > 0
            else None
        )
        peak = initial_capital
        drawdowns = []
        for nav in navs:
            peak = max(peak, nav)
            drawdowns.append(nav / peak - 1)
        mdd = min(drawdowns)
        period_risk_free = (1 + self.risk_free_rate) ** (1 / self.periods_per_year) - 1
        sharpe = (
            (statistics.mean(returns) - period_risk_free)
            / sample_volatility
            * math.sqrt(self.periods_per_year)
            if sample_volatility is not None and sample_volatility > 0
            else None
        )
        trade_count = sum(
            position.executed_trade is not None
            for row in rows
            for position in row.positions
        )
        items = {
            "initial_capital": initial_capital,
            "final_equity": navs[-1],
            "total_return": navs[-1] / initial_capital - 1,
            "cagr": cagr,
            "mdd": mdd,
            "annualized_volatility": (
                sample_volatility * math.sqrt(self.periods_per_year)
                if sample_volatility is not None
                else None
            ),
            "sharpe": sharpe,
            "calmar": cagr / abs(mdd) if cagr is not None and mdd < 0 else None,
            "session_count": len(rows),
            "trade_count": trade_count,
            "turnover": math.fsum(row.turnover for row in rows),
            "total_transaction_cost": math.fsum(row.transaction_cost for row in rows),
            "total_financing_cost": math.fsum(row.financing_cost for row in rows),
            "total_cash_return": math.fsum(row.cash_return for row in rows),
            "average_gross_exposure": statistics.mean(
                row.gross_exposure for row in rows
            ),
            "maximum_gross_exposure": max(row.gross_exposure for row in rows),
            "average_net_exposure": statistics.mean(row.net_exposure for row in rows),
            "periods_per_year": self.periods_per_year,
            "risk_free_rate": self.risk_free_rate,
        }
        metrics = [
            Metric(
                name=name,
                value=value,
                strategy_id=results.strategy_id,
                portfolio_id=results.portfolio_id,
            )
            for name, value in items.items()
        ]
        if baseline is not None:
            active_return = navs[-1] / initial_capital - 1
            baseline_return = (
                baseline.results[-1].nav / self._initial_capital(baseline) - 1
            )
            metrics.extend(
                (
                    Metric(
                        name="baseline_total_return",
                        value=baseline_return,
                        strategy_id=results.strategy_id,
                        portfolio_id=results.portfolio_id,
                        cohort_id=baseline.strategy_id,
                    ),
                    Metric(
                        name="excess_total_return",
                        value=active_return - baseline_return,
                        strategy_id=results.strategy_id,
                        portfolio_id=results.portfolio_id,
                        cohort_id=baseline.strategy_id,
                    ),
                )
            )
        return Metrics(tuple(metrics), schema_version=2, currency=results.currency)


__all__ = ["PortfolioStrategyEvaluator"]
