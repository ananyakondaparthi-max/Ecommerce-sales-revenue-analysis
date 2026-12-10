"""Module 7: geography profile (read-only).

Checks the location data in MySQL before any geography analysis:
which tables hold it, how complete it is, and how many orders each
state and city has. Runs SELECT queries only; changes nothing in the
database. Saves a copy of the output to
reports/results/module7_geography_profile.txt.

Run from the project root:
    venv\\Scripts\\python.exe src\\geography_profile.py
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

OUT = Path(__file__).resolve().parents[1] / "reports" / "results" / "module7_geography_profile.txt"
LAT_MIN, LAT_MAX, LNG_MIN, LNG_MAX = -34.0, 5.5, -74.0, -34.0  # rough box around Brazil
MIN_ORDERS = 100  # below this, a state or city is too small to rank reliably

lines: list[str] = []


def say(s: object = "") -> None:
    print(s)
    lines.append(str(s))


def main() -> None:
    engine = get_engine()
    with engine.connect() as conn:

        def q(sql: str) -> pd.DataFrame:
            return pd.read_sql(text(sql), conn)

        say(f"MODULE 7 - GEOGRAPHY PROFILE  ({datetime.now():%Y-%m-%d %H:%M:%S})")
        say(f"Database: {q('SELECT DATABASE() AS db').iloc[0, 0]}")

        cols = q("""
            SELECT c.table_name AS t, c.column_name AS col
            FROM information_schema.columns c
            JOIN information_schema.tables b
              ON b.table_schema = c.table_schema AND b.table_name = c.table_name
            WHERE c.table_schema = DATABASE() AND b.table_type = 'BASE TABLE'
        """)
        tables = cols.groupby("t")["col"].apply(set).to_dict()

        def find(role: str, *need: str) -> str | None:
            hits = sorted(t for t, cs in tables.items() if set(need) <= cs)
            if len(hits) > 1:
                say(f"NOTE: several tables could be '{role}': {hits}. Using {hits[0]}.")
            return hits[0] if hits else None

        # 1. Which tables hold what
        role_tables = {
            "customers": find("customers", "customer_id", "customer_state", "customer_city"),
            "sellers": find("sellers", "seller_id", "seller_state"),
            "orders": find("orders", "order_id", "customer_id", "order_status"),
            "order_items": find("order_items", "order_id", "seller_id", "price", "freight_value"),
        }
        say("\n== 1. Tables used ==")
        for role, t in role_tables.items():
            n = int(q(f"SELECT COUNT(*) AS n FROM `{t}`").iloc[0, 0]) if t else 0
            say(f"{role:<12} -> {t or 'NOT FOUND'}" + (f"  ({n:,} rows)" if t else ""))
        if not all(role_tables.values()):
            say("STOPPED: a required table was not found. Nothing else was checked.")
            return
        C, S, O, I = (role_tables[k] for k in ("customers", "sellers", "orders", "order_items"))

        # 2. Completeness and value ranges
        say("\n== 2. Completeness of location columns ==")
        say("(cities_exact vs cities_as_mysql_compares: a gap means the same city is spelled several ways)")
        for prefix, t in (("customer", C), ("seller", S)):
            have = tables[t]
            parts = ["COUNT(*) AS `rows`"]
            for f in ("zip_code_prefix", "city", "state", "lat", "lng"):
                if f"{prefix}_{f}" in have:
                    parts.append(f"SUM(`{prefix}_{f}` IS NULL) AS `{f}_null`")
            if f"{prefix}_city" in have:
                parts.append(f"COUNT(DISTINCT CAST(`{prefix}_city` AS BINARY)) AS cities_exact")
                parts.append(f"COUNT(DISTINCT TRIM(`{prefix}_city`)) AS cities_as_mysql_compares")
            parts.append(f"COUNT(DISTINCT `{prefix}_state`) AS states")
            if {f"{prefix}_lat", f"{prefix}_lng"} <= have:
                parts.append(
                    f"SUM(`{prefix}_lat` NOT BETWEEN {LAT_MIN} AND {LAT_MAX} "
                    f"OR `{prefix}_lng` NOT BETWEEN {LNG_MIN} AND {LNG_MAX}) AS coords_outside_brazil"
                )
            row = q(f"SELECT {', '.join(parts)} FROM `{t}`").iloc[0]
            say(f"-- {t}")
            for k, v in row.items():
                say(f"   {k:<26} {0 if pd.isna(v) else int(v):,}")

        # 3. Orders by customer state
        say(f"\n== 3. Orders by customer state (SMALL = fewer than {MIN_ORDERS} delivered) ==")
        st = q(f"""
            SELECT c.customer_state AS state, COUNT(*) AS orders,
                   SUM(o.order_status = 'delivered') AS delivered
            FROM `{O}` o JOIN `{C}` c ON c.customer_id = o.customer_id
            GROUP BY c.customer_state ORDER BY orders DESC
        """)
        st["delivered"] = st["delivered"].astype(int)
        share = 100 * st["orders"] / st["orders"].sum()
        st["pct_orders"] = share.round(1)
        st["cum_pct"] = share.cumsum().round(1)
        st["flag"] = st["delivered"].lt(MIN_ORDERS).map({True: "SMALL", False: ""})
        say(st.to_string(index=False))
        say(f"States: {len(st)} | top 3 share of orders: {share.head(3).sum():.1f}% "
            f"| SMALL states: {int((st['flag'] == 'SMALL').sum())}")

        # 4. Join coverage
        say("\n== 4. Join coverage ==")
        checks = {
            "orders with no matching customer":
                f"SELECT COUNT(*) FROM `{O}` o LEFT JOIN `{C}` c ON c.customer_id = o.customer_id WHERE c.customer_id IS NULL",
            "item lines with no matching order":
                f"SELECT COUNT(*) FROM `{I}` i LEFT JOIN `{O}` o ON o.order_id = i.order_id WHERE o.order_id IS NULL",
            "item lines with no matching seller":
                f"SELECT COUNT(*) FROM `{I}` i LEFT JOIN `{S}` s ON s.seller_id = i.seller_id WHERE s.seller_id IS NULL",
        }
        if "customer_unique_id" in tables[C]:
            checks["unique customers recorded in 2+ states"] = (
                f"SELECT COUNT(*) FROM (SELECT customer_unique_id FROM `{C}` "
                f"GROUP BY customer_unique_id HAVING COUNT(DISTINCT customer_state) > 1) z"
            )
        for label, sql in checks.items():
            say(f"   {label:<40} {int(q(sql).iloc[0, 0]):,}")

        # 5. Seller location and same-state vs cross-state shipping
        say("\n== 5. Seller location and shipping routes ==")
        ss = q(f"SELECT seller_state AS state, COUNT(*) AS sellers FROM `{S}` "
               f"GROUP BY seller_state ORDER BY sellers DESC")
        say(f"Seller states: {len(ss)} | top 5:")
        say(ss.head(5).to_string(index=False))
        rt = q(f"""
            SELECT CASE WHEN c.customer_state = s.seller_state THEN 'same state'
                        ELSE 'different state' END AS route,
                   COUNT(*) AS item_lines, COUNT(DISTINCT i.order_id) AS orders
            FROM `{I}` i
            JOIN `{O}` o ON o.order_id = i.order_id
            JOIN `{C}` c ON c.customer_id = o.customer_id
            JOIN `{S}` s ON s.seller_id = i.seller_id
            GROUP BY route
        """)
        say(rt.to_string(index=False))
        say("(An order with several sellers can appear in both rows.)")

        # 6. Cities
        say(f"\n== 6. Cities (delivered orders; ranking needs at least {MIN_ORDERS}) ==")
        ct = q(f"""
            SELECT c.customer_state AS state, c.customer_city AS city, COUNT(*) AS orders
            FROM `{O}` o JOIN `{C}` c ON c.customer_id = o.customer_id
            WHERE o.order_status = 'delivered'
            GROUP BY c.customer_state, c.customer_city
            ORDER BY orders DESC
        """)
        big = ct[ct["orders"] >= MIN_ORDERS]
        say(f"City-state pairs: {len(ct):,} | with {MIN_ORDERS}+ orders: {len(big):,} "
            f"({100 * big['orders'].sum() / ct['orders'].sum():.1f}% of delivered orders)")
        say(ct.head(10).to_string(index=False))


if __name__ == "__main__":
    try:
        main()
    finally:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nSaved: {OUT}")
