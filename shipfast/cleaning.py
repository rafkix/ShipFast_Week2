"""T4: shipment cleaning."""
from __future__ import annotations

import json
import pathlib

import pandas as pd

from .parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight  # noqa: F401

CLEAN_COLUMNS = ["shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city", "created_at",
                 "promised_date", "weight_kg", "cost", "currency", "status", "updated_at"]


def load_reference(data_dir) -> tuple[list[dict], dict]:
    """Given: returns (carriers, cities) from carriers.json and cities.json."""
    d = pathlib.Path(data_dir)
    carriers = json.loads((d / "carriers.json").read_text(encoding="utf-8"))["carriers"]
    cities = json.loads((d / "cities.json").read_text(encoding="utf-8"))
    return carriers, cities


def read_shipments(path) -> pd.DataFrame:
    """Given: every column as a string, empty cells as "" (not NaN)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")


def clean_shipments(raw: pd.DataFrame, carriers: list[dict], cities: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """T4. Returns (clean, rejects). See TASKS.md for the exact rules, columns and order."""
    rows, errors = _clean_rows(raw.itertuples(index=False), carriers, cities)
    clean = pd.DataFrame(rows, columns=CLEAN_COLUMNS, dtype=object)
    clean["weight_kg"] = clean["weight_kg"].astype(float)
    rejects = pd.DataFrame(errors, columns=["row", "shipment_id", "reason"])
    return clean, rejects


def _clean_rows(records, carriers, cities):
    codes = {c["code"].strip().upper() for c in carriers}
    aliases = {alias.strip().casefold(): city for city, names in cities.items()
               for alias in [city, *names]}
    latest = {}
    errors = []
    for n, row in enumerate(records, 1):
        sid = row.shipment_id.strip()
        if not sid:
            errors.append((n, "", "MISSING_ID"))
        elif sid not in latest or row.updated_at >= latest[sid][1].updated_at:
            # Fixed-width local ISO timestamps sort chronologically.
            latest[sid] = n, row

    rows = []
    for sid, (n, row) in sorted(latest.items()):
        try:
            reason = "BAD_DATE"
            created = parse_datetime(row.created_at)
            promised = parse_date(row.promised_date)
            if created is None:
                raise ValueError
            reason = "BAD_WEIGHT"
            weight = parse_weight(row.weight_kg)
            if weight is None or weight <= 0:
                raise ValueError
            reason = "BAD_COST"
            cost = parse_amount(row.cost)
            if cost is None or cost <= 0:
                raise ValueError
        except ValueError:
            errors.append((n, sid, reason))
            continue

        code = row.carrier_code.strip().upper()
        origin = aliases.get(row.origin_city.strip().casefold())
        dest = aliases.get(row.dest_city.strip().casefold())
        status = row.status.strip().lower().replace("-", "_").replace(" ", "_")
        if status == "canceled":
            status = "cancelled"
        if code not in codes:
            errors.append((n, sid, "UNKNOWN_CARRIER"))
        elif not origin or not dest:
            errors.append((n, sid, "UNKNOWN_CITY"))
        elif status not in {"created", "in_transit", "delivered", "cancelled", "lost"}:
            errors.append((n, sid, "BAD_STATUS"))
        else:
            rows.append((sid, normalize_phone(row.customer_phone), code, origin, dest,
                         created, promised, weight, cost, row.currency.strip().upper(),
                         status, parse_datetime(row.updated_at)))
    return rows, sorted(errors)
