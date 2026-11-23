"""Trading costs. For a scalper these often decide whether a strategy makes money at all."""

from __future__ import annotations

from dataclasses import dataclass

from spy0dte.models import Side


@dataclass(frozen=True, slots=True)
class FeeModel:
    """Per-order option fees in dollars.

    The defaults approximate Interactive Brokers Pro fixed pricing for US options as of
    September 2026. They are an estimate: check them against the broker's current fee
    schedule before trusting a backtest.
    """

    # IBKR's commission per contract depends on the option's premium.
    commission_per_contract: float = 0.65  # premium >= $0.10
    commission_low_premium: float = 0.50  # premium >= $0.05 and < $0.10
    commission_very_low_premium: float = 0.25  # premium < $0.05
    min_commission_per_order: float = 1.00
    max_commission_per_order: float | None = None
    commission_on_sells: bool = True  # False where closing trades are commission-free
    # Pass-through fees charged on top of the commission.
    clearing_per_contract: float = 0.025  # OCC clearing
    cat_per_contract: float = 0.0003  # Consolidated Audit Trail
    regulatory_per_contract: float = 0.02  # options regulatory fee (ORF); approximate
    finra_taf_per_contract_sold: float = 0.00329  # FINRA trading activity fee, sells only

    def commission(self, qty: int, price: float, side: Side = Side.BUY) -> float:
        if side is Side.SELL and not self.commission_on_sells:
            return 0.0
        if price < 0.05:
            rate = self.commission_very_low_premium
        elif price < 0.10:
            rate = self.commission_low_premium
        else:
            rate = self.commission_per_contract
        total = max(rate * qty, self.min_commission_per_order)
        if self.max_commission_per_order is not None:
            total = min(total, self.max_commission_per_order)
        return total

    def order_fees(self, side: Side, qty: int, price: float) -> float:
        """Total cost of one fill: commission plus pass-through fees."""
        per_contract = self.clearing_per_contract + self.cat_per_contract
        per_contract += self.regulatory_per_contract
        if side is Side.SELL:
            per_contract += self.finra_taf_per_contract_sold
        return self.commission(qty, price, side) + per_contract * qty


# Tradier Pro ($10/month) charges no commission on SPY options, only pass-through fees.
TRADIER_PRO = FeeModel(
    commission_per_contract=0.0,
    commission_low_premium=0.0,
    commission_very_low_premium=0.0,
    min_commission_per_order=0.0,
    clearing_per_contract=0.0775,
)


# tastytrade charges $1 per contract to open, capped at $10 per order, and nothing to close.
# The bot only buys to open and sells to close, so "sells are free" matches that. The
# clearing fee is an estimate: check both against tastytrade's current pricing page.
TASTYTRADE = FeeModel(
    commission_per_contract=1.00,
    commission_low_premium=1.00,
    commission_very_low_premium=1.00,
    min_commission_per_order=0.0,
    max_commission_per_order=10.00,
    commission_on_sells=False,
    clearing_per_contract=0.10,
)
