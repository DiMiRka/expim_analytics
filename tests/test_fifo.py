from datetime import date

import pytest

from app.fifo import Allocation, NotEnoughStock, Receipt, Sale, allocate


def dec(day):
    return date(2026, 12, day)


RECEIPTS_A = [Receipt(1, dec(1), 1, 800_00), Receipt(2, dec(3), 3, 1000_00)]
RECEIPTS_B = [Receipt(3, dec(4), 5, 600_00)]

OZON_A = Sale(1, dec(5), 2)
WB_A = Sale(2, dec(6), 1)
OZON_B = Sale(3, dec(7), 2)


def cost(allocations, sale):
    return sum(a.qty * a.unit_cost_kop for a in allocations if a.sale_id == sale.id)


def stock(receipts, allocations):
    left = {r.id: r.qty for r in receipts}
    for a in allocations:
        left[a.receipt_id] -= a.qty
    return left


def test_control_figures():
    a = allocate(RECEIPTS_A, [OZON_A, WB_A])
    b = allocate(RECEIPTS_B, [OZON_B])

    assert cost(a, OZON_A) == 1800_00
    assert cost(a, WB_A) == 1000_00
    assert cost(b, OZON_B) == 1200_00

    assert stock(RECEIPTS_A, a) == {1: 0, 2: 1}
    assert stock(RECEIPTS_B, b) == {3: 3}


def test_sale_is_split_between_two_receipts():
    assert allocate(RECEIPTS_A, [OZON_A]) == [
        Allocation(sale_id=1, receipt_id=1, qty=1, unit_cost_kop=800_00),
        Allocation(sale_id=1, receipt_id=2, qty=1, unit_cost_kop=1000_00),
    ]


def test_backdated_receipt_changes_cost_of_past_sales():
    backdated = Receipt(4, dec(2), 2, 900_00)

    result = allocate([*RECEIPTS_A, backdated], [OZON_A, WB_A])

    assert cost(result, OZON_A) == 1700_00
    assert cost(result, WB_A) == 900_00


def test_sale_over_stock_is_rejected():
    extra = Sale(4, dec(8), 2)

    with pytest.raises(NotEnoughStock) as error:
        allocate(RECEIPTS_A, [OZON_A, WB_A, extra])

    assert error.value.sale == extra
    assert error.value.available == 1


def test_future_receipt_is_not_available_for_earlier_sale():
    early = Sale(4, dec(2), 2)

    with pytest.raises(NotEnoughStock) as error:
        allocate(RECEIPTS_A, [early])

    assert error.value.available == 1


def test_backdated_sale_can_break_a_later_one():
    backdated = Sale(4, dec(4), 2)

    with pytest.raises(NotEnoughStock) as error:
        allocate(RECEIPTS_A, [OZON_A, WB_A, backdated])

    assert error.value.sale == WB_A
    assert error.value.available == 0


def test_receipt_on_the_same_day_goes_before_sale():
    receipt = Receipt(9, dec(5), 2, 700_00)
    sale = Sale(1, dec(5), 2)

    assert cost(allocate([receipt], [sale]), sale) == 1400_00


def test_same_day_operations_go_by_id():
    receipts = [Receipt(2, dec(1), 1, 1000_00), Receipt(1, dec(1), 1, 800_00)]
    first, second = Sale(1, dec(5), 1), Sale(2, dec(5), 1)

    result = allocate(receipts, [second, first])

    assert cost(result, first) == 800_00
    assert cost(result, second) == 1000_00
