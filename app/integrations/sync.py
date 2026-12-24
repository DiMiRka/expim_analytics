import logging
from collections import Counter, defaultdict

import psycopg

from app import formatting
from app.integrations.adapters import MarketplaceSale, parse_ozon, parse_wb
from app.integrations.client import fetch
from app.inventory.operations import OperationRejected, import_sale
from app.inventory.products import marketplace_product_ids

ADAPTERS = {"Ozon": parse_ozon, "WB": parse_wb}

FIELD_NAMES = {
    "day": "дата",
    "qty": "количество",
    "unit_price_kop": "цена",
    "commission": "комиссия",
    "logistics": "логистика",
    "ads": "реклама",
}

logger = logging.getLogger(__name__)


def sync_sales(conn: psycopg.Connection, corrected: bool = False) -> list[dict]:
    """Каждая продажа пишется своей транзакцией: одна ошибка не отменяет остальные"""
    run_ids = {name: _start_run(conn, name) for name in ADAPTERS}
    counts, messages, failed = defaultdict(Counter), defaultdict(list), set()

    sales = []
    for name, parse in ADAPTERS.items():
        try:
            sales += parse(fetch(name, corrected))
        except Exception:
            logger.exception("Загрузка %s не удалась", name)
            failed.add(name)
            messages[name].append("Не удалось получить данные")

    product_ids = marketplace_product_ids(conn)
    for sale in sorted(sales, key=lambda sale: (sale.day, sale.marketplace, sale.external_id)):
        status, message = _import(conn, sale, product_ids)
        counts[sale.marketplace][status] += 1
        if message:
            messages[sale.marketplace].append(
                f"{sale.external_id} от {formatting.day(sale.day)}: {message}"
            )

    return [
        _finish_run(conn, run_id, "failed" if name in failed else "done", counts[name], messages[name])
        for name, run_id in run_ids.items()
    ]


def _import(
    conn: psycopg.Connection, sale: MarketplaceSale, product_ids: dict[tuple[str, str], int]
) -> tuple[str, str | None]:
    product_id = product_ids.get((sale.marketplace, sale.product_external_id))
    if product_id is None:
        return "rejected", f"товар {sale.product_external_id} не сопоставлен с нашим"
    try:
        status, changes = import_sale(
            conn,
            sale.external_id,
            product_id,
            sale.marketplace,
            sale.day,
            sale.qty,
            sale.unit_price_kop,
            sale.commission_kop,
            sale.logistics_kop,
            sale.ads_kop,
        )
    except OperationRejected as error:
        return "rejected", str(error)
    except (psycopg.IntegrityError, psycopg.DataError):
        logger.exception("Продажа %s не прошла проверку базы", sale.external_id)
        return "rejected", "данные не прошли проверку базы"
    return status, _describe(changes)


def _describe(changes: dict[str, tuple]) -> str | None:
    if not changes:
        return None
    return "изменилось: " + ", ".join(
        f"{FIELD_NAMES[field]} {_value(field, old)} → {_value(field, new)}"
        for field, (old, new) in changes.items()
    )


def _value(field: str, value) -> str:
    if field == "day":
        return formatting.day(value)
    if field == "qty":
        return f"{value} шт"
    return formatting.money(value)


def _start_run(conn: psycopg.Connection, marketplace: str) -> int:
    return conn.execute(
        "INSERT INTO sync_runs (marketplace) VALUES (%s) RETURNING id", (marketplace,)
    ).fetchone()["id"]


def _finish_run(
    conn: psycopg.Connection, run_id: int, status: str, counts: Counter, messages: list[str]
) -> dict:
    return conn.execute(
        """
        UPDATE sync_runs
        SET status = %s, created = %s, updated = %s, unchanged = %s, rejected = %s, messages = %s
        WHERE id = %s
        RETURNING *
        """,
        (
            status,
            counts["created"],
            counts["updated"],
            counts["unchanged"],
            counts["rejected"],
            messages,
            run_id,
        ),
    ).fetchone()
