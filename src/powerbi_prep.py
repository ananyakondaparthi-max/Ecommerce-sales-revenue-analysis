"""Module 9: Power BI data preparation and validation (read-only on the database).

Builds a star schema for the dashboard from the validated MySQL tables and the
Module 8.1 customer file, then checks every total against independent SQL.

CSV tables (data/processed/powerbi/, must be Git-ignored):
  fact_orders       one row per revenue order: revenue, freight, delivery, review, payment
  fact_order_items  one row per item of a revenue order: product revenue and freight
  dim_customer      one row per customer_unique_id: first purchase, repeat status, cohort, RFM
  dim_product       one row per product: category
  dim_date          one row per calendar day (full years)
  dim_state         one row per customer state: name, region, map location

Revenue = item price (items_total, no freight) on revenue orders, as in Modules 5-8.
Order measures use fact_orders and product measures use fact_order_items, so no
measure sums across a join.

Also writes powerbi/power_query.m, powerbi/olist_theme.json and
reports/results/module9_powerbi_validation.txt. Refuses to overwrite unless --overwrite.

Run from the project root:
    venv\\Scripts\\python.exe src\\powerbi_prep.py [--overwrite]
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text

from db_utils import get_engine
from rfm_analysis import PATTERNS, SEGMENTS, git_rc, import_side_effects, num

ROOT = Path(__file__).resolve().parents[1]
PROFILE_PY = ROOT / "src" / "rfm_profile.py"
RFM_CSV = ROOT / "data" / "processed" / "rfm_customers.csv"
DATA_OUT = ROOT / "data" / "processed" / "powerbi"
PB = ROOT / "powerbi"
M_OUT = PB / "power_query.m"
THEME_OUT = PB / "olist_theme.json"
REPORT = ROOT / "reports" / "results" / "module9_powerbi_validation.txt"
TABLES = ["dim_date", "dim_state", "dim_product", "dim_customer", "fact_orders", "fact_order_items"]
WINDOW = (pd.Timestamp("2017-01-01"), pd.Timestamp("2018-08-31"))

R_ORDERS, R_NOITEM = 98207, 8
R_SCOPE_ORDERS, R_SCOPE_CUST, R_SCOPE_REV = 97515, 94326, 13418106.05
R_REPEAT_ALL = 2040
R_SEGMENTS = {"Champions": 1063, "Loyal Customers": 387, "At Risk": 566, "New Customers": 18299,
              "Promising": 18285, "About to Sleep": 18623, "Lapsed High-Value": 7266, "Hibernating": 29837}
R_M7_LATE, R_M7_REVIEW = 6.8, 4.16

STATES = {
    "AC": ("Acre", "North"), "AL": ("Alagoas", "Northeast"), "AP": ("Amap\u00e1", "North"),
    "AM": ("Amazonas", "North"), "BA": ("Bahia", "Northeast"), "CE": ("Cear\u00e1", "Northeast"),
    "DF": ("Distrito Federal", "Centre-West"), "ES": ("Esp\u00edrito Santo", "Southeast"),
    "GO": ("Goi\u00e1s", "Centre-West"), "MA": ("Maranh\u00e3o", "Northeast"),
    "MT": ("Mato Grosso", "Centre-West"), "MS": ("Mato Grosso do Sul", "Centre-West"),
    "MG": ("Minas Gerais", "Southeast"), "PA": ("Par\u00e1", "North"), "PB": ("Para\u00edba", "Northeast"),
    "PR": ("Paran\u00e1", "South"), "PE": ("Pernambuco", "Northeast"), "PI": ("Piau\u00ed", "Northeast"),
    "RJ": ("Rio de Janeiro", "Southeast"), "RN": ("Rio Grande do Norte", "Northeast"),
    "RS": ("Rio Grande do Sul", "South"), "RO": ("Rond\u00f4nia", "North"), "RR": ("Roraima", "North"),
    "SC": ("Santa Catarina", "South"), "SP": ("S\u00e3o Paulo", "Southeast"), "SE": ("Sergipe", "Northeast"),
    "TO": ("Tocantins", "North"),
}
THEME = {"name": "Olist Analytics",
         "dataColors": ["#1F4E79", "#2E86C1", "#F39C12", "#27AE60", "#C0392B",
                        "#8E44AD", "#16A085", "#7F8C8D", "#D4AC0D", "#5D6D7E"],
         "background": "#FFFFFF", "foreground": "#1B2631", "tableAccent": "#1F4E79",
         "good": "#27AE60", "neutral": "#F39C12", "bad": "#C0392B"}

NEED = {
    "orders": {"order_id", "customer_id", "order_status", "order_purchase_timestamp", "is_revenue_order",
               "items_total", "order_delivered_customer_date", "order_estimated_delivery_date"},
    "customers": {"customer_id", "customer_unique_id", "customer_state"},
    "order_items": {"order_id", "product_id", "price", "freight_value"},
    "products": {"product_id", "product_category_name"},
    "order_reviews": {"order_id", "review_score", "is_latest_review"},
    "order_payments": {"order_id", "payment_type", "payment_installments", "flag_zero_value"},
}
SQL_ORDERS = """
SELECT o.order_id, c.customer_unique_id AS cust, c.customer_state AS state, o.order_status AS status,
       o.order_purchase_timestamp AS ts, o.items_total,
       o.order_delivered_customer_date AS delivered, o.order_estimated_delivery_date AS estimated
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
WHERE o.is_revenue_order
"""
SQL_REVIEWS = "SELECT order_id, review_score FROM order_reviews WHERE is_latest_review"
SQL_PAYMENTS = "SELECT order_id, payment_type, payment_installments, flag_zero_value FROM order_payments"
SQL_T1 = """SELECT COUNT(*) AS n, SUM(items_total) AS rev, SUM(items_total IS NULL) AS noitem,
SUM(order_status = 'delivered') AS deliv FROM orders WHERE is_revenue_order"""
SQL_T2 = """SELECT COUNT(DISTINCT c.customer_unique_id) AS n FROM orders o
JOIN customers c ON c.customer_id = o.customer_id WHERE o.is_revenue_order"""
SQL_T3 = """SELECT COUNT(*) AS n, SUM(oi.price) AS price, SUM(oi.freight_value) AS freight
FROM order_items oi JOIN orders o ON o.order_id = oi.order_id WHERE o.is_revenue_order"""
SQL_T4 = """SELECT YEAR(order_purchase_timestamp) AS yr, COUNT(*) AS n, SUM(items_total) AS rev
FROM orders WHERE is_revenue_order GROUP BY YEAR(order_purchase_timestamp) ORDER BY yr"""

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

WRITE = False
lines: list[str] = []
checks: list[tuple[str, bool]] = []
refs: list[tuple[str, bool]] = []
MTYPES: dict[str, list[tuple[str, str]]] = {}


class Stop(Exception):
    pass


def say(s: object = "") -> None:
    print(s)
    lines.append(str(s))


def show(df: pd.DataFrame) -> None:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].round(2)
    say(df.to_string())


def check(label: str, ok) -> None:
    checks.append((label, bool(ok)))


def ref(label: str, ok) -> None:
    refs.append((label, bool(ok)))


def close(a, b, tol: float = 0.05) -> bool:
    return abs(float(a) - float(b)) < tol


def git_safe(p: Path) -> bool:
    rel = p.relative_to(ROOT).as_posix()
    return git_rc("check-ignore", "-q", rel) == 0 and git_rc("ls-files", "--error-unmatch", rel) != 0


def m_type(s: pd.Series, col: str, money: set, dates: set, stamps: set) -> str:
    if col in dates:
        return "type date"
    if col in stamps:
        return "type datetime"
    if col in money:
        return "Currency.Type"
    if pd.api.types.is_integer_dtype(s):
        return "Int64.Type"
    if pd.api.types.is_float_dtype(s):
        return "type number"
    return "type text"


def write_table(name: str, df: pd.DataFrame, money=(), dates=(), stamps=()) -> None:
    money, dates, stamps = set(money), set(dates), set(stamps)
    MTYPES[name] = [(c, m_type(df[c], c, money, dates, stamps)) for c in df.columns]
    out = df.copy()
    for c in money:
        out[c] = out[c].round(2)
    for c in dates:
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d")
    for c in stamps:
        out[c] = pd.to_datetime(out[c]).dt.strftime("%Y-%m-%d %H:%M:%S")
    out.to_csv(DATA_OUT / f"{name}.csv", index=False, encoding="utf-8")
    say(f"  {name}: {len(out):,} rows x {len(out.columns)} columns")


def m_code() -> str:
    folder = str(DATA_OUT).replace('"', '""')
    parts = ["// Power Query loaders generated by src/powerbi_prep.py",
             "// Power BI Desktop: Home > Get data > Blank query > Advanced Editor. Paste ONE section,",
             "// click Done, then rename the query to the name in its header. Repeat for all six tables.", ""]
    for name in TABLES:
        types = ", ".join(f'{{"{c}", {t}}}' for c, t in MTYPES[name])
        parts += [f"// ===== Query name: {name} =====",
                  "let",
                  f'    Source = Csv.Document(File.Contents("{folder}\\{name}.csv"), '
                  '[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
                  "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
                  '    Blanks = Table.TransformColumns(Headers, {}, each if _ = "" then null else _),',
                  f'    Typed = Table.TransformColumnTypes(Blanks, {{{types}}}, "en-US")',
                  "in",
                  "    Typed", ""]
    return "\n".join(parts)


def load(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA_OUT / f"{name}.csv", dtype=str)


def n(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s)


def main(overwrite: bool) -> int:
    global WRITE
    csvs = [DATA_OUT / f"{t}.csv" for t in TABLES]
    outs = csvs + [M_OUT, THEME_OUT, REPORT]
    existing = [p.relative_to(ROOT).as_posix() for p in outs if p.exists()]
    if existing and not overwrite:
        raise Stop(f"output already exists: {existing}. Rerun with --overwrite to replace.")
    WRITE = True
    if not PB.is_dir():
        raise Stop("powerbi/ folder not found")
    if not RFM_CSV.exists():
        raise Stop("data/processed/rfm_customers.csv (Module 8.1) not found")
    blocked = [p.relative_to(ROOT).as_posix() for p in csvs if not git_safe(p)]
    if blocked:
        raise Stop(f"CSV outputs are not Git-ignored (or are tracked): {blocked}")
    bad = import_side_effects(PROFILE_PY)
    if bad:
        raise Stop(f"importing rfm_profile.py could run code at top level: {bad}")
    import rfm_profile as rp
    cutoff = pd.Timestamp(rp.CUTOFF)

    say(f"MODULE 9 - POWER BI DATA PREPARATION AND VALIDATION  ({datetime.now():%Y-%m-%d %H:%M:%S})")
    say(f"Revenue = item price, no freight, revenue orders | RFM cutoff {cutoff} | "
        f"trend window {WINDOW[0].date()} to {WINDOW[1].date()}")

    with get_engine().connect() as conn:
        cols = pd.read_sql(text("SELECT LOWER(table_name) AS t, LOWER(column_name) AS c "
                                "FROM information_schema.columns WHERE table_schema = DATABASE()"), conn)
        have = cols.groupby("t")["c"].apply(set).to_dict()
        lacks = {k: sorted(v - have.get(k, set())) for k, v in NEED.items()}
        lacks = {k: v for k, v in lacks.items() if v}
        if lacks:
            raise Stop(f"missing tables or columns: {lacks}")
        oi_cols = have["order_items"]
        item_id = "oi.order_item_id" if "order_item_id" in oi_cols else "NULL"
        seller = "oi.seller_id" if "seller_id" in oi_cols else "NULL"
        if "product_category_name_english" in have["products"]:
            cat_sql = ("SELECT p.product_id, p.product_category_name AS category_pt, "
                       "p.product_category_name_english AS category_en FROM products p")
            cat_src = "products.product_category_name_english"
        else:
            tr = sorted(t for t, c in have.items() if t != "products"
                        and {"product_category_name", "product_category_name_english"} <= c)
            if tr:
                cat_sql = ("SELECT p.product_id, p.product_category_name AS category_pt, "
                           "t.product_category_name_english AS category_en FROM products p "
                           f"LEFT JOIN {tr[0]} t ON t.product_category_name = p.product_category_name")
                cat_src = f"{tr[0]}.product_category_name_english"
            else:
                cat_sql = ("SELECT p.product_id, p.product_category_name AS category_pt, "
                           "NULL AS category_en FROM products p")
                cat_src = "products.product_category_name (no English translation table found)"
        o = pd.read_sql(text(SQL_ORDERS), conn)
        it = pd.read_sql(text(
            f"SELECT oi.order_id, {item_id} AS order_item_id, oi.product_id, {seller} AS seller_id, "
            "oi.price, oi.freight_value FROM order_items oi JOIN orders o ON o.order_id = oi.order_id "
            "WHERE o.is_revenue_order"), conn)
        prod = pd.read_sql(text(cat_sql), conn)
        rv = pd.read_sql(text(SQL_REVIEWS), conn)
        pay = pd.read_sql(text(SQL_PAYMENTS), conn)
        t1 = pd.read_sql(text(SQL_T1), conn).iloc[0]
        t2 = pd.read_sql(text(SQL_T2), conn).iloc[0]
        t3 = pd.read_sql(text(SQL_T3), conn).iloc[0]
        t4 = pd.read_sql(text(SQL_T4), conn)
    say(f"Category names from: {cat_src}")

    # ---------- 1. build ----------
    o["ts"] = pd.to_datetime(o["ts"])
    o["items_total"] = num(o["items_total"])
    for c in ("delivered", "estimated"):
        o[c] = pd.to_datetime(o[c], errors="coerce")
    it["price"] = num(it["price"])
    it["freight_value"] = num(it["freight_value"])
    check("revenue orders: one row per order_id", o["order_id"].is_unique)

    agg = (it.groupby("order_id").agg(item_count=("price", "size"), price_sum=("price", "sum"),
                                       freight_sum=("freight_value", "sum")).reset_index())
    f = o.merge(agg, on="order_id", how="left", validate="one_to_one")
    has = f["item_count"].notna()
    check("items_total is blank exactly when an order has no items", (f["items_total"].isna() == ~has).all())
    check("items_total = SUM(order_items.price) for every order with items",
          (f["items_total"] - f["price_sum"]).abs().max() < 0.005)

    f = f.sort_values(["cust", "ts", "order_id"]).reset_index(drop=True)
    first = f.groupby("cust")["ts"].transform("min")
    f["is_first_order"] = (~f.duplicated("cust")).astype(int)
    f["purchase_type"] = np.where(f["ts"] < first + pd.Timedelta(hours=24), "First purchase", "Repeat purchase")
    f["months_since_first"] = ((f["ts"].dt.year - first.dt.year) * 12 + (f["ts"].dt.month - first.dt.month)).astype(int)
    f["is_delivered"] = (f["status"] == "delivered").astype(int)
    timed = f["status"].eq("delivered") & f["delivered"].notna() & f["estimated"].notna()
    f["is_timed"] = timed.astype(int)
    f["is_late"] = (timed & (f["delivered"].dt.normalize() > f["estimated"].dt.normalize())).astype(int)
    f["delivery_days"] = ((f["delivered"] - f["ts"]).dt.total_seconds() / 86400).where(timed).round(2)
    f["days_vs_estimate"] = ((f["delivered"].dt.normalize() - f["estimated"].dt.normalize())
                             .dt.days.where(timed).astype("Int64"))
    rv["review_score"] = num(rv["review_score"])
    check("latest reviews: at most one per order", rv["order_id"].is_unique)
    f["review_score"] = f["order_id"].map(rv.groupby("order_id")["review_score"].max()).round().astype("Int64")
    pay["payment_installments"] = num(pay["payment_installments"])
    p = pay[num(pay["flag_zero_value"]).fillna(0).astype(int) != 1]
    ptypes = p.groupby("order_id")["payment_type"].agg(lambda s: "+".join(sorted(set(map(str, s)))))
    f["payment_pattern"] = f["order_id"].map(ptypes.map(PATTERNS).fillna("other mix")).fillna("no non-zero payment")
    f["max_installments"] = f["order_id"].map(p.groupby("order_id")["payment_installments"].max()).round().astype("Int64")
    f["item_revenue"] = f["items_total"].fillna(0.0)
    f["freight"] = f["freight_sum"].fillna(0.0)
    f["item_count"] = f["item_count"].fillna(0).astype(int)
    f["has_items"] = f["item_count"].gt(0).astype(int)
    f["in_rfm_scope"] = ((f["ts"] <= cutoff) & f["has_items"].eq(1)).astype(int)
    f["purchase_date"] = f["ts"].dt.normalize()
    check("every order has a customer state", f["state"].notna().all())

    # dim_customer
    occ = rp.occasions(o)
    g = f.groupby("cust")
    last = g.tail(1).set_index("cust")
    dc = pd.DataFrame({"first_purchase_date": g["ts"].min().dt.normalize(),
                       "last_purchase_date": g["ts"].max().dt.normalize(),
                       "orders_all": g.size(),
                       "lifetime_item_revenue": g["item_revenue"].sum()})
    dc["customer_state"] = last["state"].reindex(dc.index)
    dc["occasions_all"] = occ.reindex(dc.index).fillna(0).astype(int)
    dc["customer_type"] = np.where(dc["occasions_all"] >= 2, "Repeat", "One-time")
    dc["cohort_month"] = dc["first_purchase_date"].dt.to_period("M").dt.to_timestamp()
    rep_orders = g["purchase_type"].apply(lambda s: (s == "Repeat purchase").any())
    check("purchase_type agrees with 24-hour occasions (repeat customers identical)",
          (rep_orders.reindex(dc.index) == (dc["customer_type"] == "Repeat")).all())
    rfm = pd.read_csv(RFM_CSV, dtype={"customer_unique_id": str, "rfm_code": str})
    check("rfm_customers.csv: one row per customer", rfm["customer_unique_id"].is_unique)
    rfm = rfm.set_index("customer_unique_id")[["segment", "rfm_code", "r_score", "f_score", "m_score",
                                               "recency_days", "occasions", "monetary"]]
    rfm.columns = ["rfm_segment", "rfm_code", "r_score", "f_score", "m_score",
                   "rfm_recency_days", "rfm_occasions", "rfm_monetary"]
    check("every RFM customer exists in dim_customer", rfm.index.isin(dc.index).all())
    dc = dc.join(rfm)
    dc["in_rfm_scope"] = dc["rfm_segment"].notna().astype(int)
    dc["rfm_segment"] = dc["rfm_segment"].fillna("Not in RFM scope")
    dc["segment_order"] = dc["rfm_segment"].map({s: i + 1 for i, s in enumerate(SEGMENTS)}).fillna(len(SEGMENTS) + 1).astype(int)
    for c in ("r_score", "f_score", "m_score", "rfm_recency_days", "rfm_occasions"):
        dc[c] = dc[c].astype("Int64")
    scope_cust = set(f.loc[f["in_rfm_scope"] == 1, "cust"])
    check("RFM customers = customers with in-scope orders", set(dc.index[dc["in_rfm_scope"] == 1]) == scope_cust)
    dc = dc.rename_axis("customer_unique_id").reset_index()[[
        "customer_unique_id", "customer_state", "first_purchase_date", "last_purchase_date", "cohort_month",
        "orders_all", "occasions_all", "customer_type", "lifetime_item_revenue", "in_rfm_scope", "rfm_segment",
        "segment_order", "rfm_code", "r_score", "f_score", "m_score", "rfm_recency_days", "rfm_occasions",
        "rfm_monetary"]]

    # dim_date
    start = pd.Timestamp(year=f["purchase_date"].min().year, month=1, day=1)
    end = pd.Timestamp(year=f["purchase_date"].max().year, month=12, day=31)
    dd = pd.DataFrame({"date": pd.date_range(start, end, freq="D")})
    dd["year"] = dd["date"].dt.year
    dd["quarter"] = "Q" + dd["date"].dt.quarter.astype(str)
    dd["month_num"] = dd["date"].dt.month
    dd["month_name"] = dd["date"].dt.strftime("%b")
    dd["month_start"] = dd["date"].dt.to_period("M").dt.to_timestamp()
    dd["year_month"] = dd["date"].dt.strftime("%Y-%m")
    dd["year_month_key"] = dd["year"] * 100 + dd["month_num"]
    dd["in_analysis_window"] = dd["date"].between(*WINDOW).astype(int)

    # dim_state
    st = sorted(f["state"].dropna().unique())
    ds = pd.DataFrame({"state": st})
    ds["state_name"] = ds["state"].map(lambda s: STATES.get(s, (s, "Unknown"))[0])
    ds["region"] = ds["state"].map(lambda s: STATES.get(s, (s, "Unknown"))[1])
    ds["map_location"] = ds["state_name"] + ", Brazil"
    check("every state code recognised", all(s in STATES for s in st))

    # dim_product
    check("products: one row per product_id (category join did not duplicate)", prod["product_id"].is_unique)
    prod = prod.drop_duplicates("product_id")
    dp = pd.DataFrame({"product_id": sorted(it["product_id"].unique())}).merge(prod, on="product_id", how="left")
    missing_prod = int(dp["category_pt"].isna().sum())
    dp["category"] = (dp["category_en"].fillna(dp["category_pt"]).fillna("unknown")
                      .astype(str).str.replace("_", " ").str.strip())
    dp["category_pt"] = dp["category_pt"].fillna("unknown")
    dp["product_label"] = dp["category"] + " | " + dp["product_id"].str[:8]
    dp = dp[["product_id", "product_label", "category", "category_pt"]]
    no_cat = int((dp["category"] == "unknown").sum())
    say(f"Products sold: {len(dp):,} | not in products table: {missing_prod} | without category: {no_cat}")

    # fact_order_items
    fi = it.merge(f[["order_id", "cust", "state", "purchase_date"]], on="order_id", how="left", validate="many_to_one")
    fi["order_item_id"] = pd.to_numeric(fi["order_item_id"], errors="coerce")
    if fi["order_item_id"].isna().any():
        fi["order_item_id"] = fi.groupby("order_id").cumcount() + 1
    fi["order_item_id"] = fi["order_item_id"].astype(int)
    fi["line_key"] = fi["order_id"] + "-" + fi["order_item_id"].astype(str)
    fi = fi.rename(columns={"cust": "customer_unique_id", "state": "customer_state"})[[
        "line_key", "order_id", "order_item_id", "product_id", "seller_id", "customer_unique_id",
        "customer_state", "purchase_date", "price", "freight_value"]]
    fo = f.rename(columns={"cust": "customer_unique_id", "state": "customer_state", "ts": "purchase_ts",
                           "status": "order_status"})[[
        "order_id", "customer_unique_id", "customer_state", "purchase_ts", "purchase_date", "order_status",
        "is_delivered", "has_items", "item_count", "item_revenue", "freight", "is_first_order", "purchase_type",
        "months_since_first", "is_timed", "is_late", "delivery_days", "days_vs_estimate", "review_score",
        "payment_pattern", "max_installments", "in_rfm_scope"]]

    # ---------- 2. write ----------
    say("\n== 1. Tables written to data/processed/powerbi/ ==")
    DATA_OUT.mkdir(parents=True, exist_ok=True)
    write_table("dim_date", dd, dates={"date", "month_start"})
    write_table("dim_state", ds)
    write_table("dim_product", dp)
    write_table("dim_customer", dc, money={"lifetime_item_revenue", "rfm_monetary"},
                dates={"first_purchase_date", "last_purchase_date", "cohort_month"})
    write_table("fact_orders", fo, money={"item_revenue", "freight"}, dates={"purchase_date"}, stamps={"purchase_ts"})
    write_table("fact_order_items", fi, money={"price", "freight_value"}, dates={"purchase_date"})
    M_OUT.write_text(m_code(), encoding="utf-8")
    THEME_OUT.write_text(json.dumps(THEME, indent=2), encoding="utf-8")
    say("Written: powerbi/power_query.m, powerbi/olist_theme.json")

    # ---------- 3. validation on the written CSVs ----------
    r = {t: load(t) for t in TABLES}
    fo, fi, dcu, dpr, dda, dst = (r[k] for k in ("fact_orders", "fact_order_items", "dim_customer",
                                                 "dim_product", "dim_date", "dim_state"))
    say("\n== 2. Keys and relationships (on the CSVs Power BI will load) ==")
    keys = {"dim_date": "date", "dim_state": "state", "dim_product": "product_id",
            "dim_customer": "customer_unique_id", "fact_orders": "order_id", "fact_order_items": "line_key"}
    for t, k in keys.items():
        check(f"{t}: {k} unique and never blank", r[t][k].notna().all() and r[t][k].is_unique)
    rels = [("fact_orders", "purchase_date", "dim_date", "date"),
            ("fact_order_items", "purchase_date", "dim_date", "date"),
            ("fact_orders", "customer_unique_id", "dim_customer", "customer_unique_id"),
            ("fact_order_items", "customer_unique_id", "dim_customer", "customer_unique_id"),
            ("fact_orders", "customer_state", "dim_state", "state"),
            ("fact_order_items", "customer_state", "dim_state", "state"),
            ("fact_order_items", "product_id", "dim_product", "product_id"),
            ("fact_order_items", "order_id", "fact_orders", "order_id")]
    for ft, fc, dt, dk in rels:
        check(f"{ft}[{fc}] -> {dt}[{dk}]: every value matches", r[ft][fc].notna().all() and r[ft][fc].isin(r[dt][dk]).all())
    d = pd.to_datetime(dda["date"])
    check("dim_date: continuous daily range", (d.diff().dropna() == pd.Timedelta(days=1)).all())
    say("All relationship checks listed under CHECKS.")

    say("\n== 3. Dashboard tables vs independent SQL ==")
    has = fo["has_items"] == "1"
    rev, fr = n(fo["item_revenue"]).sum(), n(fo["freight"]).sum()
    tot = [("Revenue orders", len(fo), int(t1["n"])),
           ("Item revenue (orders)", rev, float(t1["rev"])),
           ("Orders without items", int((~has).sum()), int(t1["noitem"])),
           ("Delivered orders", int(n(fo["is_delivered"]).sum()), int(t1["deliv"])),
           ("Customers (dim_customer)", len(dcu), int(t2["n"])),
           ("Customers (distinct in fact_orders)", fo["customer_unique_id"].nunique(), int(t2["n"])),
           ("Order items", len(fi), int(t3["n"])),
           ("Item revenue (items)", n(fi["price"]).sum(), float(t3["price"])),
           ("Freight (orders)", fr, float(t3["freight"])),
           ("Freight (items)", n(fi["freight_value"]).sum(), float(t3["freight"]))]
    show(pd.DataFrame(tot, columns=["measure", "dashboard_csv", "sql"]).set_index("measure"))
    for label, a, b in tot:
        check(f"{label}: CSV = SQL", close(a, b))
    check("no double counting: order revenue = item revenue", close(rev, n(fi["price"]).sum()))
    check("no double counting: order freight = item freight", close(fr, n(fi["freight_value"]).sum()))
    check("dim_customer lifetime revenue = item revenue", close(n(dcu["lifetime_item_revenue"]).sum(), rev))
    check("dim_customer orders = revenue orders", int(n(dcu["orders_all"]).sum()) == len(fo))
    check("one first order per customer", int(n(fo["is_first_order"]).sum()) == len(dcu))
    yr = fo.assign(yr=fo["purchase_date"].str[:4].astype(int), rev=n(fo["item_revenue"])).groupby("yr") \
        .agg(orders=("order_id", "size"), revenue=("rev", "sum"))
    t4 = t4.assign(yr=t4["yr"].astype(int), n=t4["n"].astype(int), rev=t4["rev"].map(lambda v: float(v or 0))).set_index("yr")
    show(yr.join(t4.rename(columns={"n": "sql_orders", "rev": "sql_revenue"})))
    check("orders and revenue by year: CSV = SQL",
          yr.index.equals(t4.index) and (yr["orders"] == t4["n"]).all() and ((yr["revenue"] - t4["rev"]).abs() < 0.05).all())

    say("\n== 4. Agreement with earlier modules ==")
    scope = fo[fo["in_rfm_scope"] == "1"]
    scope_rev = n(scope["item_revenue"]).sum()
    rfm_in = dcu[dcu["in_rfm_scope"] == "1"]
    rfm_rev = n(rfm_in["rfm_monetary"]).sum()
    rep_n = int((dcu["customer_type"] == "Repeat").sum())
    seg = rfm_in.groupby("rfm_segment").size()
    timed_n = n(fo["is_timed"]).sum()
    late_pct = 100 * n(fo["is_late"]).sum() / timed_n
    rev_all = n(fo["review_score"]).mean()
    rev_del = n(fo.loc[fo["is_delivered"] == "1", "review_score"]).mean()
    agree = [("Revenue orders (Module 8.1)", len(fo), R_ORDERS),
             ("Orders without items (Module 8.0)", int((~has).sum()), R_NOITEM),
             ("RFM-scope orders (Module 8.0)", len(scope), R_SCOPE_ORDERS),
             ("RFM-scope revenue (Module 8.0)", scope_rev, R_SCOPE_REV),
             ("RFM customers (Module 8.1)", len(rfm_in), R_SCOPE_CUST),
             ("RFM monetary total (Module 8.1)", rfm_rev, R_SCOPE_REV),
             ("Repeat customers, all data (Module 5 R1)", rep_n, R_REPEAT_ALL)]
    show(pd.DataFrame(agree, columns=["measure", "dashboard_csv", "reference"]).set_index("measure"))
    for label, a, b in agree:
        check(f"{label} = {b:,}", close(a, b))
    for s, k in R_SEGMENTS.items():
        check(f"segment {s} = {k:,} (Module 8.1)", int(seg.get(s, 0)) == k)
    say(f"Late delivery: {late_pct:.2f}% (Module 7: {R_M7_LATE}%) | avg review, delivered: {rev_del:.3f} "
        f"(Module 7: {R_M7_REVIEW}) | avg review, all revenue orders: {rev_all:.3f}")
    ref(f"late delivery % rounds to Module 7's {R_M7_LATE}%", round(late_pct, 1) == R_M7_LATE)
    ref(f"avg review (delivered) rounds to Module 7's {R_M7_REVIEW}", round(rev_del, 2) == R_M7_REVIEW)

    # ---------- 5. targets ----------
    say("\n== 5. Dashboard target values (no filters) - compare with the DAX validation query ==")
    say("DAX returns percentages as fractions (0.0686 = 6.86%).")
    tg = [("Orders", len(fo)), ("Orders with Items", int(has.sum())), ("Item Revenue", rev), ("Freight", fr),
          ("AOV", rev / has.sum()), ("Customers", fo["customer_unique_id"].nunique()),
          ("Customer Count", len(dcu)), ("New Customers", int(n(fo["is_first_order"]).sum())),
          ("Repeat Customers", rep_n), ("Repeat Customer Rate", rep_n / len(dcu)),
          ("Delivered Orders", int(n(fo["is_delivered"]).sum())), ("Late Delivery %", late_pct / 100),
          ("Avg Delivery Days", n(fo["delivery_days"]).mean()), ("Avg Review Score", rev_all),
          ("Avg Review (Delivered)", rev_del), ("Items Sold", len(fi)), ("Product Revenue", n(fi["price"]).sum()),
          ("Product Freight", n(fi["freight_value"]).sum()), ("RFM Customers", len(rfm_in)),
          ("RFM Revenue", rfm_rev), ("RFM Scope Revenue", scope_rev)]
    for k, v in tg:
        say(f"  {k:<24} {v:>18,}" if isinstance(v, (int, np.integer)) else f"  {k:<24} {v:>18,.4f}")

    say("\n-- RFM segments")
    sg = (rfm_in.assign(m=n(rfm_in["rfm_monetary"]), o=n(rfm_in["segment_order"])).groupby("rfm_segment")
          .agg(order=("o", "first"), customers=("m", "size"), revenue=("m", "sum")).sort_values("order"))
    sg["pct_rev"] = 100 * sg["revenue"] / rfm_rev
    show(sg)
    say("\n-- Top 10 categories (item revenue)")
    cat = fi.assign(price=n(fi["price"])).merge(dpr[["product_id", "category"]], on="product_id") \
        .groupby("category").agg(items=("price", "size"), revenue=("price", "sum")).sort_values("revenue", ascending=False)
    cat["pct_rev"] = 100 * cat["revenue"] / cat["revenue"].sum()
    show(cat.head(10))
    say(f"Categories: {len(cat)}")
    say("\n-- Top 10 states (item revenue)")
    sts = fo.assign(rev=n(fo["item_revenue"]), fr=n(fo["freight"]), late=n(fo["is_late"]), timed=n(fo["is_timed"]),
                    rs=n(fo["review_score"])).groupby("customer_state") \
        .agg(orders=("order_id", "size"), revenue=("rev", "sum"), freight=("fr", "sum"), late=("late", "sum"),
             timed=("timed", "sum"), avg_review=("rs", "mean"))
    sts["late_pct"] = 100 * sts["late"] / sts["timed"]
    sts["freight_pct"] = 100 * sts["freight"] / sts["revenue"]
    show(sts.drop(columns=["late", "timed"]).sort_values("revenue", ascending=False).head(10))
    say("\n-- Orders and revenue by month (trend visuals use the analysis window)")
    mo = fo.assign(m=fo["purchase_date"].str[:7], rev=n(fo["item_revenue"])).groupby("m") \
        .agg(orders=("order_id", "size"), revenue=("rev", "sum"))
    mo["in_window"] = [WINDOW[0].strftime("%Y-%m") <= m <= WINDOW[1].strftime("%Y-%m") for m in mo.index]
    show(mo)
    say("\n-- Payment patterns (orders)")
    show(fo["payment_pattern"].value_counts().to_frame("orders"))

    # ---------- summary ----------
    say("\n== CHECKS ==")
    for label, ok in checks:
        say(f"  {'PASS' if ok else 'FAIL'}  {label}")
    say("\n== REFERENCE COMPARISONS (definitions may differ; not counted as failures) ==")
    for label, ok in refs:
        say(f"  {'MATCH' if ok else 'DIFFERS'}  {label}")
    failed = sum(not ok for _, ok in checks)
    say(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    say("OVERALL: ALL CHECKS PASSED" if failed == 0 else f"OVERALL: {failed} CHECK(S) FAILED")
    return failed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    failed = 1
    try:
        failed = main(args.overwrite)
    except Stop as e:
        say(f"STOPPED: {e}")
    except Exception:
        say("ERROR:\n" + traceback.format_exc())
    finally:
        if WRITE:
            REPORT.parent.mkdir(parents=True, exist_ok=True)
            REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"\nSaved: {REPORT}")
        else:
            print("\nReport not written.")
    sys.exit(1 if failed else 0)