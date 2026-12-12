"""EMI (instalment) schedule helpers."""
from __future__ import annotations


def split_amount(total: float, n: int) -> list[float]:
    """Split ``total`` rupees into ``n`` instalments (paise precision)."""
    if n <= 0:
        raise ValueError("n must be positive")
    if total < 0:
        raise ValueError("total must be non-negative")
    each = round(total / n, 2)
    return [each] * n


def allocate_payment(payment: float, instalments: list[float]) -> list[float]:
    """Apply a payment to instalments oldest-first; returns the amount applied to each."""
    applied: list[float] = []
    remaining = round(payment, 2)
    for due in instalments:
        take = min(due, remaining)
        applied.append(round(take, 2))
        remaining = round(remaining - take, 2)
    return applied
