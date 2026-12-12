import pytest

from collectx import emi


def test_divisible_amount_splits_equally():
    assert emi.split_amount(900, 3) == [300.0, 300.0, 300.0]


def test_returns_n_instalments():
    assert len(emi.split_amount(12345.67, 12)) == 12


@pytest.mark.parametrize("total,n", [(1000, 3), (100, 3), (50, 7)])
def test_schedule_never_overcharges(total, n):
    """Ledger rule: a schedule must never ask the borrower for more than the amount owed."""
    assert round(sum(emi.split_amount(total, n)), 2) <= total


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        emi.split_amount(100, 0)


def test_allocate_payment_oldest_first():
    assert emi.allocate_payment(500, [300, 300, 300]) == [300, 200, 0]


def test_allocate_partial_payment_totals():
    applied = emi.allocate_payment(450.5, [333.33, 333.33, 333.34])
    assert round(sum(applied), 2) == 450.5
