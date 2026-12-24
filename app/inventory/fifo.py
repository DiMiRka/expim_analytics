from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Receipt:
    id: int
    day: date
    qty: int
    unit_cost_kop: int


@dataclass(frozen=True)
class Sale:
    id: int
    day: date
    qty: int


@dataclass(frozen=True)
class Allocation:
    sale_id: int
    receipt_id: int
    qty: int
    unit_cost_kop: int


class NotEnoughStock(Exception):
    def __init__(self, sale: Sale, available: int):
        self.sale = sale
        self.available = available
        super().__init__(
            f"На {sale.day:%d.%m.%Y} доступно {available} шт, для продажи нужно {sale.qty} шт"
        )


def allocate(receipts: Iterable[Receipt], sales: Iterable[Sale]) -> list[Allocation]:
    """Распределяет продажи одного товара по партиям. Принимает всю историю товара, не период"""
    lots = sorted(receipts, key=lambda lot: (lot.day, lot.id))
    left = {lot.id: lot.qty for lot in lots}
    allocations = []

    for sale in sorted(sales, key=lambda sale: (sale.day, sale.id)):
        arrived = [lot for lot in lots if lot.day <= sale.day and left[lot.id] > 0]
        available = sum(left[lot.id] for lot in arrived)
        if available < sale.qty:
            raise NotEnoughStock(sale, available)

        need = sale.qty
        for lot in arrived:
            if need == 0:
                break
            taken = min(need, left[lot.id])
            left[lot.id] -= taken
            need -= taken
            allocations.append(Allocation(sale.id, lot.id, taken, lot.unit_cost_kop))

    return allocations
