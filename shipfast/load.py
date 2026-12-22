"""T9: idempotent load into PostgreSQL."""
from __future__ import annotations

import psycopg  # noqa: F401

DDL = """
CREATE SCHEMA IF NOT EXISTS shipfast;
CREATE TABLE IF NOT EXISTS shipfast.shipments (
    shipment_id    text PRIMARY KEY,
    customer_phone text,
    carrier_code   text NOT NULL,
    origin_city    text NOT NULL,
    dest_city      text NOT NULL,
    created_at     timestamp NOT NULL,
    promised_date  date,
    weight_kg      numeric(10,3) NOT NULL,
    cost           numeric(14,2) NOT NULL,
    currency       char(3) NOT NULL,
    status         text NOT NULL,
    updated_at     timestamp NOT NULL
);
"""


def load_shipments(clean, dsn: str) -> None:
    """T9. Create the table if needed and upsert `clean` (re-running must not duplicate; older data never wins)."""
    from .cleaning import CLEAN_COLUMNS

    columns = ", ".join(CLEAN_COLUMNS)
    params = ", ".join(["%s"] * len(CLEAN_COLUMNS))
    updates = ", ".join(f"{col} = EXCLUDED.{col}" for col in CLEAN_COLUMNS[1:])
    sql = f"""
        INSERT INTO shipfast.shipments AS stored ({columns}) VALUES ({params})
        ON CONFLICT (shipment_id) DO UPDATE SET {updates}
        WHERE EXCLUDED.updated_at > stored.updated_at
    """
    data = clean[CLEAN_COLUMNS].astype(object)
    rows = data.where(data.notna(), None).itertuples(index=False, name=None)
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(DDL)
        cur.executemany(sql, rows)
