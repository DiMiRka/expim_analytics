from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.formatting import MOSCOW


@dataclass(frozen=True)
class MarketplaceSale:
    marketplace: str
    external_id: str
    product_external_id: str
    day: date
    qty: int
    unit_price_kop: int
    commission_kop: int
    logistics_kop: int
    ads_kop: int


def parse_ozon(response: dict[str, Any]) -> list[MarketplaceSale]:
    """В одном отправлении может быть несколько товаров, время приходит в UTC"""
    return [
        MarketplaceSale(
            marketplace="Ozon",
            external_id=f"{posting['posting_number']}/{product['sku']}",
            product_external_id=str(product["sku"]),
            day=datetime.fromisoformat(posting["in_process_at"]).astimezone(MOSCOW).date(),
            qty=product["quantity"],
            unit_price_kop=_kop(product["price"]),
            commission_kop=_kop(product["commission"]),
            logistics_kop=_kop(product["logistics"]),
            ads_kop=_kop(product["advertising"]),
        )
        for posting in response["result"]["postings"]
        for product in posting["products"]
    ]


def parse_wb(response: list[dict[str, Any]]) -> list[MarketplaceSale]:
    """Время приходит уже московское, без часового пояса"""
    return [
        MarketplaceSale(
            marketplace="WB",
            external_id=row["srid"],
            product_external_id=str(row["nmId"]),
            day=datetime.fromisoformat(row["date"]).date(),
            qty=row["quantity"],
            unit_price_kop=_kop(row["retailPrice"]),
            commission_kop=_kop(row["commissionRub"]),
            logistics_kop=_kop(row["deliveryRub"]),
            ads_kop=_kop(row["promotionRub"]),
        )
        for row in response
    ]


def _kop(rub: str | int | Decimal) -> int:
    kop = Decimal(rub) * 100
    if kop != int(kop):
        raise ValueError(f"Сумма {rub} не делится на копейки")
    return int(kop)
