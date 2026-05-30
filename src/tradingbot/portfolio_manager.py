"""Portfolio-level allocation and cross-asset risk management."""

from __future__ import annotations

import numpy as np
from decimal import Decimal
from typing import Any

from .config import Settings
from .logger import logger


class PortfolioManager:
    """Allocates capital across multiple trading pairs with correlation-aware caps."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.products = settings.products if settings.products else [settings.product_id]
        self.lookback = settings.cross_correlation_lookback
        self._price_history: dict[str, list[float]] = {}
        self._position_sizes: dict[str, Decimal] = {}

    def record_prices(self, prices: dict[str, float]) -> None:
        for pid, price in prices.items():
            hist = self._price_history.setdefault(pid, [])
            hist.append(float(price))
            if len(hist) > self.lookback * 2:
                hist.pop(0)

    def _compute_log_returns(self, pid: str) -> np.ndarray:
        hist = self._price_history.get(pid, [])
        if len(hist) < self.lookback + 1:
            return np.array([])
        prices = np.array(hist[-self.lookback - 1:])
        return np.diff(np.log(prices))

    def correlation_matrix(self) -> dict[str, dict[str, float]]:
        rets = {pid: self._compute_log_returns(pid) for pid in self.products}
        valid = {k: v for k, v in rets.items() if len(v) >= self.lookback}
        pids = sorted(valid.keys())
        n = len(pids)
        corr: dict[str, dict[str, float]] = {pi: {pj: 0.0 for pj in pids} for pi in pids}
        for i, pi in enumerate(pids):
            for j, pj in enumerate(pids):
                if i == j:
                    corr[pi][pj] = 1.0
                elif i < j:
                    c = float(np.corrcoef(valid[pi], valid[pj])[0, 1])
                    if np.isnan(c):
                        c = 0.0
                    corr[pi][pj] = corr[pj][pi] = round(c, 3)
        return corr

    def correlated_groups(self, threshold: float = 0.7) -> dict[str, list[str]]:
        corr = self.correlation_matrix()
        groups: dict[str, list[str]] = {}
        visited: set[str] = set()
        for pid in sorted(self.products):
            if pid not in visited:
                group = [pid]
                visited.add(pid)
                for other in sorted(self.products):
                    if other != pid and other not in visited and corr.get(pid, {}).get(other, 0.0) >= threshold:
                        group.append(other)
                        visited.add(other)
                groups[pid] = group
        return groups

    def allocate(self, signals: dict[str, dict[str, Any]], total_balance: Decimal) -> dict[str, Decimal]:
        """Return notional size per product given raw signals and balance.

        Parameters
        ----------
        signals : dict[str, dict]
            Per-product signal metadata such as {'signal': 'BUY', 'confidence': 0.62, 'volatility': 0.015}
        total_balance : Decimal
            Total available capital.

        Returns
        -------
        dict[str, Decimal]
            Notional exposure per product (may be zero if risk limits hit).
        """
        if not signals or total_balance <= 0:
            return {pid: Decimal("0") for pid in self.products}

        base_size = total_balance * self.settings.trade_size_pct_of_balance
        max_total = total_balance * self.settings.max_portfolio_risk_pct
        max_per_pair = total_balance * self.settings.single_pair_max_risk_pct

        corr_groups = self.correlated_groups()
        group_exposures: dict[str, Decimal] = {}
        allocations: dict[str, Decimal] = {}

        for pid, meta in signals.items():
            if pid not in self.products:
                continue
            conf = Decimal(str(meta.get("confidence", 0.0)))
            if conf < 0.55:
                allocations[pid] = Decimal("0")
                continue

            size = base_size * conf
            if size > max_per_pair:
                size = max_per_pair
            if size < total_balance * Decimal("0.001"):
                size = Decimal("0")
            allocations[pid] = size

            for group_leader, members in corr_groups.items():
                if pid in members:
                    group_exposures[group_leader] = group_exposures.setdefault(group_leader, Decimal("0")) + size

            if len([v for v in allocations.values() if v > 0]) > self.settings.max_correlated_pairs:
                sorted_by_conf = sorted(
                    [(p, meta.get("confidence", 0)) for p, meta in signals.items()],
                    key=lambda x: x[1],
                    reverse=True,
                )
                keep = {x[0] for x in sorted_by_conf[: self.settings.max_correlated_pairs]}
                for p in list(allocations):
                    if p not in keep:
                        allocations[p] = Decimal("0")

        total_allocated = sum(allocations.values(), Decimal("0"))
        if total_allocated > max_total and total_allocated > 0:
            scale = float(max_total / total_allocated)
            allocations = {
                pid: Decimal(str(float(size) * scale))
                for pid, size in allocations.items()
            }

        return allocations

    def check_group_risk(self, new_alloc: dict[str, Decimal], threshold: float = 0.7) -> dict[str, Any]:
        warnings: dict[str, Any] = {}
        corr = self.correlation_matrix()
        groups = self.correlated_groups(threshold=threshold)
        for leader, members in groups.items():
            group_sum = sum(new_alloc.get(m, Decimal("0")) for m in members)
            max_total = Decimal(str(self.settings.max_portfolio_risk_pct))
            if group_sum > 0 and max_total > 0 and group_sum > max_total:
                warnings[leader] = {
                    "members": members,
                    "group_sum": str(group_sum),
                    "limit": str(max_total),
                }
                logger.warning("Cross-asset group risk exceeded for %s: %s > %s", leader, group_sum, max_total)
        return warnings
