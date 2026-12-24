CREATE TABLE IF NOT EXISTS products (
    id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS marketplace_products (
    marketplace text   NOT NULL CHECK (marketplace IN ('Ozon', 'WB')),
    external_id text   NOT NULL,
    product_id  bigint NOT NULL REFERENCES products (id),
    PRIMARY KEY (marketplace, external_id)
);

CREATE TABLE IF NOT EXISTS receipts (
    id            bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id    bigint  NOT NULL REFERENCES products (id),
    day           date    NOT NULL,
    qty           integer NOT NULL CHECK (qty > 0),
    unit_cost_kop bigint  NOT NULL CHECK (unit_cost_kop >= 0)
);

CREATE TABLE IF NOT EXISTS sales (
    id             bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id     bigint  NOT NULL REFERENCES products (id),
    marketplace    text    NOT NULL CHECK (marketplace IN ('Ozon', 'WB')),
    day            date    NOT NULL,
    qty            integer NOT NULL CHECK (qty > 0),
    unit_price_kop bigint  NOT NULL CHECK (unit_price_kop >= 0),
    external_id    text,
    UNIQUE (marketplace, external_id)
);

CREATE TABLE IF NOT EXISTS sale_expenses (
    sale_id    bigint NOT NULL REFERENCES sales (id),
    kind       text   NOT NULL CHECK (kind IN ('commission', 'logistics', 'ads')),
    amount_kop bigint NOT NULL CHECK (amount_kop >= 0),
    PRIMARY KEY (sale_id, kind)
);

CREATE TABLE IF NOT EXISTS fifo_allocations (
    sale_id       bigint  NOT NULL REFERENCES sales (id),
    receipt_id    bigint  NOT NULL REFERENCES receipts (id),
    qty           integer NOT NULL CHECK (qty > 0),
    unit_cost_kop bigint  NOT NULL,
    PRIMARY KEY (sale_id, receipt_id)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    marketplace text        NOT NULL,
    started_at  timestamptz NOT NULL DEFAULT now(),
    status      text        NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')),
    created     integer     NOT NULL DEFAULT 0,
    updated     integer     NOT NULL DEFAULT 0,
    unchanged   integer     NOT NULL DEFAULT 0,
    rejected    integer     NOT NULL DEFAULT 0,
    messages    text[]      NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS receipts_product ON receipts (product_id);
CREATE INDEX IF NOT EXISTS sales_product ON sales (product_id);
CREATE INDEX IF NOT EXISTS sales_day ON sales (day);
CREATE INDEX IF NOT EXISTS allocations_receipt ON fifo_allocations (receipt_id);

-- LATERAL, а не подзапросы в SELECT: их PostgreSQL повторяет для каждой колонки, где нужна сумма
CREATE OR REPLACE VIEW sale_results AS
SELECT *, revenue_kop - cost_kop - expenses_kop AS profit_kop
FROM (
    SELECT
        s.id AS sale_id,
        s.day,
        s.marketplace,
        s.product_id,
        p.name AS product,
        s.qty,
        s.unit_price_kop,
        s.external_id,
        s.qty * s.unit_price_kop AS revenue_kop,
        lots.cost_kop,
        spent.expenses_kop
    FROM sales s
    JOIN products p ON p.id = s.product_id
    CROSS JOIN LATERAL (
        SELECT SUM(a.qty * a.unit_cost_kop)::bigint AS cost_kop
        FROM fifo_allocations a
        WHERE a.sale_id = s.id
    ) AS lots
    CROSS JOIN LATERAL (
        SELECT COALESCE(SUM(e.amount_kop), 0)::bigint AS expenses_kop
        FROM sale_expenses e
        WHERE e.sale_id = s.id
    ) AS spent
) AS sale;
