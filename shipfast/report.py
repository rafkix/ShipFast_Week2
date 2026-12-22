"""Carrier KPIs and currency conversion."""
from decimal import Decimal
from statistics import mean

import pandas as pd

REPORT_COLUMNS = ["carrier_code", "carrier_name", "shipments", "delivered", "on_time_rate",
                  "avg_transit_hours", "revenue_usd"]


def carrier_report(clean: pd.DataFrame, metrics: pd.DataFrame, carriers: list[dict], get_rate) -> pd.DataFrame:
    by_id = {m.shipment_id: m for m in metrics.itertuples(index=False)}
    groups = {c["code"].strip().upper(): [] for c in carriers}
    for s in clean.itertuples(index=False):
        if s.status != "cancelled":
            groups[s.carrier_code].append(s)

    rows = []
    for carrier in carriers:
        code = carrier["code"].strip().upper()
        shipments = groups[code]
        hours, flags = [], []
        revenue = Decimal(0)
        for s in shipments:
            m = by_id[s.shipment_id]
            if pd.notna(m.delivered_at):
                hours.append(float(m.transit_hours))
            if pd.notna(m.on_time):
                flags.append(bool(m.on_time))
            rate = get_rate(s.created_at.date(), s.currency)
            revenue += s.cost / Decimal(str(rate))
        rows.append((code, carrier["name"], len(shipments), len(hours),
                     round(mean(flags), 4) if flags else None,
                     round(mean(hours), 2) if hours else None, float(round(revenue, 2))))
    return pd.DataFrame(sorted(rows), columns=REPORT_COLUMNS, dtype=object)
