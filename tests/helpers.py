from datetime import date

from app.reports import queries

PRODUCT_A = 1
PRODUCT_B = 2


def dec(day):
    return date(2026, 12, day)


MONTH = dec(1), dec(31)


def metrics(row):
    margin = row["margin"]
    return (
        row["revenue_kop"] / 100,
        row["cost_kop"] / 100,
        row["expenses_kop"] / 100,
        row["profit_kop"] / 100,
        margin if margin is None else float(margin),
    )


def stock(conn, as_of):
    return [
        (row["product"], row["left_qty"], row["value_kop"] / 100)
        for row in queries.stock(conn, as_of)
    ]
