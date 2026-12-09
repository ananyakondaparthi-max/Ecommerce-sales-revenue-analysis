"""
Module 2: Data cleaning for the Olist Brazilian e-commerce dataset.

Usage (works from any folder):
    python src/clean_data.py               # stops if any output file already exists
    python src/clean_data.py --overwrite   # replaces outputs (only after approval)

Raw CSVs in data/raw/ are opened read-only and never written.
If any validation check fails, nothing is written.
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"
LOG_PATH = REPORTS / "cleaning_log.csv"
REPORT_PATH = REPORTS / "cleaning_report.md"

RAW_FILES = {
    "orders": "olist_orders_dataset.csv",
    "customers": "olist_customers_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "order_payments": "olist_order_payments_dataset.csv",
    "order_reviews": "olist_order_reviews_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "translation": "product_category_name_translation.csv",
}
OUTPUT_FILES = {
    "orders": "orders_clean.csv",
    "customers": "customers_clean.csv",
    "order_items": "order_items_clean.csv",
    "order_payments": "order_payments_clean.csv",
    "order_reviews": "order_reviews_clean.csv",
    "products": "products_clean.csv",
    "sellers": "sellers_clean.csv",
    "geolocation": "geolocation_clean.csv",
    "translation": "category_translation_clean.csv",
}
ZIP_COLS = {
    "customers": "customer_zip_code_prefix",
    "sellers": "seller_zip_code_prefix",
    "geolocation": "geolocation_zip_code_prefix",
}
DATE_COLS = {
    "orders": ["order_purchase_timestamp", "order_approved_at",
               "order_delivered_carrier_date", "order_delivered_customer_date",
               "order_estimated_delivery_date"],
    "order_items": ["shipping_limit_date"],
    "order_reviews": ["review_creation_date", "review_answer_timestamp"],
}
PRIMARY_KEYS = {
    "orders": ["order_id"],
    "customers": ["customer_id"],
    "order_items": ["order_id", "order_item_id"],
    "order_payments": ["order_id", "payment_sequential"],
    "order_reviews": ["review_id", "order_id"],
    "products": ["product_id"],
    "sellers": ["seller_id"],
    "geolocation": ["geolocation_zip_code_prefix"],
    "translation": ["product_category_name"],
}

# --------------------------------------------------------------- approved settings
TREND_START, TREND_END = "2017-01", "2018-08"                 # Decision 1
NON_REVENUE_STATUSES = ["canceled", "unavailable"]            # Decision 2
SHIPPING_LIMIT_CUTOFF = pd.Timestamp("2019-01-01")            # DQ-18
MISMATCH_TOLERANCE_BRL = 1.0                                  # DQ-19
MANUAL_TRANSLATIONS = {                                       # Decisions 6 and 8
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_and_food_preparers",
    "unknown": "unknown",
}
NO_PAYMENT_ORDER_ID = "bfbd0f9bdef84302105ad712db648a6c"      # DQ-11

# ------------------------------------------------ expected counts (Module 1 findings)
RAW_ROWS = {"orders": 99_441, "customers": 99_441, "order_items": 112_650,
            "order_payments": 103_886, "order_reviews": 99_224, "products": 32_951,
            "sellers": 3_095, "geolocation": 1_000_163, "translation": 71}
CLEAN_ROWS = {**RAW_ROWS, "geolocation": 19_015, "translation": 74}
EXPECTED = {
    "geo_duplicates": 261_831, "geo_unique_rows": 738_332, "geo_zip_prefixes": 19_015,
    "customers_no_geo": 278, "sellers_no_geo": 7,
    "translations_added": 3, "products_unmatched_translation": 0,
    "products_any_missing_raw": 611, "products_all_info_missing": 610,
    "category_missing": 610, "weight_zero": 4, "weight_missing_after": 6,
    "trend_window": 99_092, "revenue_orders": 98_207,
    "carrier_before_purchase": 166, "delivered_before_carrier": 23,
    "canceled_with_delivery": 6, "delivered_before_purchase": 0,
    "approved_before_purchase": 0, "delivered_missing_approval": 14,
    "delivered_missing_carrier": 2, "delivered_missing_delivery": 8,
    "shipping_limit_invalid_items": 4, "shipping_limit_invalid_orders": 3,
    "price_le_zero": 0, "freight_zero": 383,
    "zero_payments": 9, "zero_voucher": 6, "zero_not_defined": 3,
    "not_defined_canceled": 3, "installments_zero": 2,
    "reviews_latest": 98_673, "review_ids_shared": 789, "orders_multi_review": 547,
    "orders_no_items": 775, "orders_no_payment": 1, "orders_comparable": 98_665,
    "no_items_by_status": {"unavailable": 603, "canceled": 164, "created": 5,
                           "invoiced": 2, "shipped": 1},
    "mismatch_over": 232, "mismatch_under": 17, "mismatch_none": 98_416,
    "mismatch_not_comparable": 776,
}

# ------------------------------------------------------------------ logging & checks
LOG: list[dict] = []
CHECKS: list[dict] = []


def _py(value):
    """Convert numpy scalars to plain Python values for clean printing."""
    return value.item() if isinstance(value, np.generic) else value


def log_step(table: str, operation: str, rows_affected, note: str = "") -> None:
    rows = int(rows_affected)
    LOG.append({"step": len(LOG) + 1, "table": table, "operation": operation,
                "rows_affected": rows, "note": note})
    print(f"  [{table}] {operation}: {rows:,}" + (f" ({note})" if note else ""))


def check(name: str, actual, expected, ok: bool | None = None) -> None:
    actual, expected = _py(actual), _py(expected)
    passed = (actual == expected) if ok is None else bool(ok)
    CHECKS.append({"check": name, "expected": expected, "actual": actual,
                   "result": "PASS" if passed else "FAIL"})


def counts(series: pd.Series) -> dict:
    return {str(k): int(v) for k, v in series.value_counts().items()}


# ------------------------------------------------------------------------- helpers
def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:                       # read-only
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_dates(df: pd.DataFrame, table: str, cols: list[str]) -> pd.DataFrame:
    """DQ-01: convert text dates to datetime and confirm no values are lost."""
    for col in cols:
        before = int(df[col].notna().sum())
        df[col] = pd.to_datetime(df[col], format="ISO8601", errors="coerce")
        lost = before - int(df[col].notna().sum())
        check(f"{table}.{col}: no values lost converting to datetime", lost, 0)
        log_step(table, f"convert {col} to datetime (DQ-01)", before, "non-empty values")
    return df


def pad_zip(df: pd.DataFrame, table: str, col: str) -> pd.DataFrame:
    """DQ-02: restore leading zeros so every zip prefix is 5 characters."""
    short = int((df[col].str.len() < 5).sum())
    df[col] = df[col].str.zfill(5)
    log_step(table, f"zero-pad {col} to 5 characters (DQ-02)", short)
    check(f"{table}.{col}: every value is 5 characters",
          int((df[col].str.len() != 5).sum()), 0)
    return df


# ---------------------------------------------------------------------------- load
def load_raw() -> tuple[dict, dict]:
    print("Loading raw files (read-only)...")
    hashes = {name: file_hash(RAW / fname) for name, fname in RAW_FILES.items()}
    raw = {}
    for name, fname in RAW_FILES.items():
        dtype = {ZIP_COLS[name]: str} if name in ZIP_COLS else None
        raw[name] = pd.read_csv(RAW / fname, dtype=dtype, encoding="utf-8-sig")
        log_step(name, "load raw file", len(raw[name]), fname)
        check(f"{name}: raw row count matches Module 1", len(raw[name]), RAW_ROWS[name])
    return raw, hashes


# -------------------------------------------------------------------- table cleaning
def clean_geolocation(geo: pd.DataFrame) -> pd.DataFrame:
    """Decision 5: remove duplicates, one row per zip prefix (median lat/lng)."""
    t, zip_col = "geolocation", ZIP_COLS["geolocation"]
    g = pad_zip(geo.copy(), t, zip_col)

    n0 = len(g)
    g = g.drop_duplicates()
    log_step(t, "remove fully duplicated rows (Decision 5)", n0 - len(g),
             f"{len(g):,} unique rows remain")
    check("geolocation duplicate rows removed", n0 - len(g), EXPECTED["geo_duplicates"])
    check("geolocation unique rows", len(g), EXPECTED["geo_unique_rows"])

    out = g.groupby(zip_col, as_index=False).agg(
        geolocation_lat=("geolocation_lat", "median"),
        geolocation_lng=("geolocation_lng", "median"),
        n_points=("geolocation_lat", "size"))
    for col in ["geolocation_city", "geolocation_state"]:
        # Most common value per zip; ties broken alphabetically (deterministic)
        mode = (g.groupby([zip_col, col]).size().reset_index(name="n")
                 .sort_values([zip_col, "n", col], ascending=[True, False, True])
                 .drop_duplicates(zip_col)[[zip_col, col]])
        out = out.merge(mode, on=zip_col, how="left", validate="one_to_one")
    log_step(t, "collapse to one row per zip prefix (Decision 5)", len(g) - len(out),
             f"{len(out):,} zip prefixes; median lat/lng, most common city/state")
    check("geolocation zip prefixes", len(out), EXPECTED["geo_zip_prefixes"])
    return out


def clean_translation(tr: pd.DataFrame) -> pd.DataFrame:
    """Decisions 6 and 8: add the 2 missing translations plus 'unknown'."""
    t = "translation"
    tr = tr.copy()
    add = pd.DataFrame({"product_category_name": list(MANUAL_TRANSLATIONS),
                        "product_category_name_english": list(MANUAL_TRANSLATIONS.values())})
    add = add[~add["product_category_name"].isin(tr["product_category_name"])]
    tr["is_manual_translation"] = False
    add["is_manual_translation"] = True
    tr = pd.concat([tr, add], ignore_index=True)
    log_step(t, "add manual translations (Decisions 6, 8)", len(add),
             ", ".join(add["product_category_name"]))
    check("translations added", len(add), EXPECTED["translations_added"])
    return tr


def clean_products(products: pd.DataFrame, translation: pd.DataFrame):
    """DQ-03, Decision 8, DQ-08."""
    t = "products"
    p = products.rename(columns={
        "product_name_lenght": "product_name_length",
        "product_description_lenght": "product_description_length"}).copy()
    log_step(t, "rename 2 misspelled columns (DQ-03)", 0, "column names only")

    info = ["product_category_name", "product_name_length",
            "product_description_length", "product_photos_qty"]
    dims = ["product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]
    check("products with any missing value (raw)",
          int(p[info + dims].isna().any(axis=1).sum()), EXPECTED["products_any_missing_raw"])
    all_info_missing = p[info].isna().all(axis=1)
    check("products missing all 4 info columns", int(all_info_missing.sum()),
          EXPECTED["products_all_info_missing"])

    missing = p["product_category_name"].isna()
    check("missing category rows = rows missing all 4 info columns",
          int((missing & all_info_missing).sum()), EXPECTED["category_missing"])
    p["flag_category_missing"] = missing
    p.loc[missing, "product_category_name"] = "unknown"
    log_step(t, "set missing category to 'unknown' (Decision 8)", missing.sum(),
             "other 3 info columns left empty")
    check("products set to 'unknown'", int(missing.sum()), EXPECTED["category_missing"])

    p["product_weight_g_original"] = p["product_weight_g"]
    zero = p["product_weight_g"].eq(0)
    p["flag_weight_zero"] = zero
    p.loc[zero, "product_weight_g"] = np.nan
    log_step(t, "treat 0 g weight as missing (Decision 8)", zero.sum(),
             "original kept in product_weight_g_original")
    check("products with 0 g weight", int(zero.sum()), EXPECTED["weight_zero"])

    no_weight = p.loc[p["product_weight_g"].isna(),
                      ["product_id", "product_category_name", "product_weight_g_original"]].copy()
    no_weight["reason"] = np.where(no_weight["product_weight_g_original"].eq(0),
                                   "0 g in raw data", "no weight/dimensions in raw data")
    check("products with no weight after cleaning (DQ-08)", len(no_weight),
          EXPECTED["weight_missing_after"])

    p = p.merge(translation[["product_category_name", "product_category_name_english"]],
                on="product_category_name", how="left", validate="many_to_one")
    unmatched = int(p["product_category_name_english"].isna().sum())
    log_step(t, "add English category name (Decision 6)", len(p) - unmatched)
    check("products with no English category", unmatched,
          EXPECTED["products_unmatched_translation"])
    return p, no_weight.sort_values("product_id").reset_index(drop=True)


def attach_coordinates(df, table, prefix, geo, expected_missing) -> pd.DataFrame:
    """DQ-02 and DQ-05: pad zips, add lat/lng, keep rows with no match."""
    zip_col = f"{prefix}_zip_code_prefix"
    out = pad_zip(df.copy(), table, zip_col)
    coords = geo[["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng"]].rename(
        columns={"geolocation_zip_code_prefix": zip_col,
                 "geolocation_lat": f"{prefix}_lat", "geolocation_lng": f"{prefix}_lng"})
    out = out.merge(coords, on=zip_col, how="left", validate="many_to_one")
    out["flag_geo_missing"] = out[f"{prefix}_lat"].isna()
    n = int(out["flag_geo_missing"].sum())
    log_step(table, "add lat/lng from cleaned geolocation (DQ-05)", len(out) - n,
             f"{n:,} rows with no match kept, coordinates empty")
    check(f"{table} rows with no geolocation match", n, expected_missing)
    check(f"{table}: row count unchanged by geolocation join", len(out), len(df))
    return out


def clean_orders(orders: pd.DataFrame) -> pd.DataFrame:
    """DQ-01, Decisions 1, 2, 7, DQ-12."""
    t = "orders"
    o = parse_dates(orders.copy(), t, DATE_COLS[t])
    pur = o["order_purchase_timestamp"]
    apr = o["order_approved_at"]
    car = o["order_delivered_carrier_date"]
    dlv = o["order_delivered_customer_date"]

    o["purchase_month"] = pur.dt.strftime("%Y-%m")
    o["in_trend_window"] = o["purchase_month"].between(TREND_START, TREND_END)
    n = int(o["in_trend_window"].sum())
    log_step(t, "add in_trend_window (Decision 1)", n, f"{len(o) - n:,} orders outside window kept")
    check("orders in trend window", n, EXPECTED["trend_window"])

    o["is_revenue_order"] = ~o["order_status"].isin(NON_REVENUE_STATUSES)
    n = int(o["is_revenue_order"].sum())
    log_step(t, "add is_revenue_order (Decision 2)", n, "excludes canceled, unavailable")
    check("revenue orders", n, EXPECTED["revenue_orders"])

    check("orders delivered before purchase", int((dlv < pur).sum()),
          EXPECTED["delivered_before_purchase"])
    check("orders approved before purchase", int((apr < pur).sum()),
          EXPECTED["approved_before_purchase"])

    delivered = o["order_status"].eq("delivered")
    flags = [
        ("flag_carrier_before_purchase", car < pur, "carrier_before_purchase", "Decision 7"),
        ("flag_delivered_before_carrier", dlv < car, "delivered_before_carrier", "Decision 7"),
        ("flag_canceled_with_delivery", o["order_status"].eq("canceled") & dlv.notna(),
         "canceled_with_delivery", "Decision 7"),
        ("flag_delivered_missing_approval", delivered & apr.isna(),
         "delivered_missing_approval", "DQ-12"),
        ("flag_delivered_missing_carrier", delivered & car.isna(),
         "delivered_missing_carrier", "DQ-12"),
        ("flag_delivered_missing_delivery", delivered & dlv.isna(),
         "delivered_missing_delivery", "DQ-12"),
    ]
    for col, mask, key, source in flags:
        o[col] = mask
        log_step(t, f"add {col} ({source})", mask.sum(), "dates not changed")
        check(f"orders: {col}", int(mask.sum()), EXPECTED[key])

    stage_flags = ["flag_carrier_before_purchase", "flag_delivered_before_carrier",
                   "flag_canceled_with_delivery"]
    o["exclude_from_delivery_stage"] = o[stage_flags].any(axis=1)
    total = int(o[stage_flags].sum().sum())
    union = int(o["exclude_from_delivery_stage"].sum())
    log_step(t, "add exclude_from_delivery_stage (Decision 7)", union,
             f"{total - union:,} orders have more than one timeline flag")
    return o


def clean_items(items: pd.DataFrame) -> pd.DataFrame:
    """DQ-01, DQ-18."""
    t = "order_items"
    i = items.copy()
    i["shipping_limit_date_original"] = i["shipping_limit_date"]   # raw text kept
    i = parse_dates(i, t, DATE_COLS[t])

    bad = i["shipping_limit_date"] >= SHIPPING_LIMIT_CUTOFF
    i["flag_shipping_limit_invalid"] = bad
    i.loc[bad, "shipping_limit_date"] = pd.NaT
    log_step(t, "set shipping limit dates after 2018 to NaT (DQ-18)", bad.sum(),
             "original kept in shipping_limit_date_original")
    check("items with invalid shipping limit", int(bad.sum()),
          EXPECTED["shipping_limit_invalid_items"])
    check("orders with invalid shipping limit", int(i.loc[bad, "order_id"].nunique()),
          EXPECTED["shipping_limit_invalid_orders"])

    check("items with price <= 0", int((i["price"] <= 0).sum()), EXPECTED["price_le_zero"])
    n_free = int((i["freight_value"] == 0).sum())
    log_step(t, "items with 0 freight (kept, likely free shipping)", n_free, "no change")
    check("items with 0 freight", n_free, EXPECTED["freight_zero"])
    return i


def clean_payments(payments: pd.DataFrame, orders_raw: pd.DataFrame) -> pd.DataFrame:
    """DQ-16, DQ-17."""
    t = "order_payments"
    p = payments.copy()

    zero = p["payment_value"].eq(0)
    p["flag_zero_value"] = zero
    log_step(t, "flag zero-value payments (DQ-16)", zero.sum(),
             "rows kept; exclude from payment-type counts")
    check("zero-value payments", int(zero.sum()), EXPECTED["zero_payments"])
    check("zero-value voucher payments",
          int((zero & p["payment_type"].eq("voucher")).sum()), EXPECTED["zero_voucher"])

    nd = p["payment_type"].eq("not_defined")
    check("not_defined payments that are 0.00 BRL", int((nd & zero).sum()),
          EXPECTED["zero_not_defined"])
    nd_status = p.loc[nd, ["order_id"]].merge(
        orders_raw[["order_id", "order_status"]], on="order_id", how="left")
    check("not_defined payments belonging to canceled orders",
          int(nd_status["order_status"].eq("canceled").sum()), EXPECTED["not_defined_canceled"])

    p["payment_installments_original"] = p["payment_installments"]
    z = p["payment_installments"].eq(0)
    p["flag_installments_corrected"] = z
    p.loc[z, "payment_installments"] = 1
    log_step(t, "change 0 installments to 1 (DQ-17)", z.sum(),
             "original kept in payment_installments_original")
    check("payments with 0 installments corrected", int(z.sum()), EXPECTED["installments_zero"])
    check("minimum installments after cleaning", int(p["payment_installments"].min()), 1)
    return p


def clean_reviews(reviews: pd.DataFrame) -> pd.DataFrame:
    """DQ-01, Decision 4."""
    t = "order_reviews"
    r = parse_dates(reviews.copy(), t, DATE_COLS[t])

    # Latest answer wins; ties broken by creation date, then review_id (deterministic)
    r = r.sort_values(["order_id", "review_answer_timestamp", "review_creation_date",
                       "review_id"], kind="mergesort")
    r["is_latest_review"] = ~r.duplicated("order_id", keep="last")
    r["flag_review_id_shared"] = r.groupby("review_id")["order_id"].transform("nunique") > 1
    r["flag_order_multiple_reviews"] = r.groupby("order_id")["review_id"].transform("size") > 1

    n_latest = int(r["is_latest_review"].sum())
    log_step(t, "add is_latest_review (Decision 4)", n_latest, "all review rows kept")
    check("latest reviews (one per order)", n_latest, EXPECTED["reviews_latest"])

    shared = int(r.loc[r["flag_review_id_shared"], "review_id"].nunique())
    log_step(t, "add flag_review_id_shared (Decision 4)", r["flag_review_id_shared"].sum(),
             f"{shared:,} review IDs")
    check("review IDs linked to more than one order", shared, EXPECTED["review_ids_shared"])

    multi = int(r.loc[r["flag_order_multiple_reviews"], "order_id"].nunique())
    log_step(t, "add flag_order_multiple_reviews (Decision 4)",
             r["flag_order_multiple_reviews"].sum(), f"{multi:,} orders")
    check("orders with more than one review", multi, EXPECTED["orders_multi_review"])
    return r


def add_order_summaries(orders, items, payments) -> pd.DataFrame:
    """Decision 3, DQ-10, DQ-11, DQ-19."""
    t = "orders"
    it = items.groupby("order_id").agg(
        n_items=("order_item_id", "size"), items_total=("price", "sum"),
        freight_total=("freight_value", "sum")).reset_index()
    pt = payments.groupby("order_id").agg(
        n_payments=("payment_sequential", "size"),
        payment_total=("payment_value", "sum")).reset_index()
    o = (orders.merge(it, on="order_id", how="left", validate="one_to_one")
               .merge(pt, on="order_id", how="left", validate="one_to_one"))

    o["has_items"] = o["n_items"].notna()
    o["has_payment"] = o["n_payments"].notna()
    for col in ["n_items", "n_payments"]:
        o[col] = o[col].fillna(0).astype(int)

    no_items = ~o["has_items"]
    log_step(t, "add has_items (DQ-10)", no_items.sum(), "orders with no items, kept")
    check("orders with no items", int(no_items.sum()), EXPECTED["orders_no_items"])
    check("orders with no items, by status", counts(o.loc[no_items, "order_status"]),
          EXPECTED["no_items_by_status"])

    no_pay = o.loc[~o["has_payment"], "order_id"].tolist()
    log_step(t, "add has_payment (DQ-11)", len(no_pay), "order kept")
    check("orders with no payment", len(no_pay), EXPECTED["orders_no_payment"])
    check("the order with no payment is the known one", no_pay, [NO_PAYMENT_ORDER_ID])

    comparable = o["has_items"] & o["has_payment"]
    diff = (o["payment_total"] - (o["items_total"] + o["freight_total"])).round(2)
    o["payment_diff"] = diff.where(comparable)
    label = np.select([diff > MISMATCH_TOLERANCE_BRL, diff < -MISMATCH_TOLERANCE_BRL],
                      ["over", "under"], default="none")
    o["payment_mismatch"] = pd.Series(label, index=o.index).where(comparable)
    for col in ["items_total", "freight_total", "payment_total"]:
        o[col] = o[col].round(2)

    vc = counts(o["payment_mismatch"])
    log_step(t, "add payment_diff and payment_mismatch (DQ-19)", comparable.sum(),
             f"over {vc.get('over', 0)}, under {vc.get('under', 0)}, none {vc.get('none', 0)}; "
             "payment values unchanged")
    check("orders compared (items and payment)", int(comparable.sum()),
          EXPECTED["orders_comparable"])
    for key in ["over", "under", "none"]:
        check(f"payment_mismatch = {key}", vc.get(key, 0), EXPECTED[f"mismatch_{key}"])
    check("payment_mismatch empty (not comparable)", int(o["payment_mismatch"].isna().sum()),
          EXPECTED["mismatch_not_comparable"])
    return o


# ------------------------------------------------------------------------ validation
def validate(raw: dict, clean: dict) -> None:
    print("Running validation checks...")
    for t, df in clean.items():
        check(f"{t}: row count after cleaning", len(df), CLEAN_ROWS[t])
        check(f"{t}: primary key {PRIMARY_KEYS[t]} is unique",
              int(df.duplicated(PRIMARY_KEYS[t]).sum()), 0)

    for t, col in [("order_items", "price"), ("order_items", "freight_value"),
                   ("order_payments", "payment_value")]:
        check(f"{t}.{col}: total unchanged by cleaning",
              round(clean[t][col].sum(), 2), round(raw[t][col].sum(), 2))
    a = clean["order_items"]["price"].sum()
    b = clean["orders"]["items_total"].sum()
    check("orders.items_total adds up to total item price", round(b, 2), round(a, 2),
          ok=abs(a - b) < 0.01)

    links = [("orders", "customer_id", "customers", "customer_id"),
             ("order_items", "order_id", "orders", "order_id"),
             ("order_items", "product_id", "products", "product_id"),
             ("order_items", "seller_id", "sellers", "seller_id"),
             ("order_payments", "order_id", "orders", "order_id"),
             ("order_reviews", "order_id", "orders", "order_id"),
             ("products", "product_category_name", "translation", "product_category_name")]
    for ft, fc, tt, tc in links:
        orphans = int((~clean[ft][fc].isin(clean[tt][tc])).sum())
        check(f"{ft}.{fc} -> {tt}.{tc}: no orphan rows", orphans, 0)


# ------------------------------------------------------------------------- loading
LOAD_DTYPES = {t: {c: str} for t, c in ZIP_COLS.items()}


def load_processed(table: str) -> pd.DataFrame:
    """Reload a cleaned file with the correct types (zip codes as text, dates as datetime).
    Only empty cells become NaN, so the value 'none' in payment_mismatch is kept."""
    return pd.read_csv(PROCESSED / OUTPUT_FILES[table], dtype=LOAD_DTYPES.get(table),
                       parse_dates=DATE_COLS.get(table), keep_default_na=False,
                       na_values=[""], encoding="utf-8")


def check_roundtrip(clean: dict) -> None:
    for t, df in clean.items():
        check(f"{t}: reloads with the same shape", load_processed(t).shape, df.shape)
    o = load_processed("orders")
    check("orders: payment_mismatch survives reload", counts(o["payment_mismatch"]),
          counts(clean["orders"]["payment_mismatch"]))
    check("orders: dates reload as datetime",
          pd.api.types.is_datetime64_any_dtype(o["order_purchase_timestamp"]), True)
    c = load_processed("customers")
    check("customers: zip prefixes reload as 5-character text",
          bool(c["customer_zip_code_prefix"].str.len().eq(5).all()), True)


# -------------------------------------------------------------------------- output
def write_outputs(clean: dict) -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    for t, df in clean.items():
        df.to_csv(PROCESSED / OUTPUT_FILES[t], index=False, encoding="utf-8", date_format="%Y-%m-%d %H:%M:%S")
        log_step(t, "write cleaned file", len(df), f"data/processed/{OUTPUT_FILES[t]}")


def _fmt(v) -> str:
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return f"{v:,}"
    return str(v).replace("|", "\\|")


def md_table(rows: list[dict], cols: list[str]) -> str:
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(_fmt(r[c]) for c in cols) + " |" for r in rows]
    return "\n".join(lines)


DECISIONS = [
    ("1", "Trend window Jan 2017 to Aug 2018", "`orders.in_trend_window`; no rows removed"),
    ("2", "Revenue excludes canceled and unavailable", "`orders.is_revenue_order`; no rows removed"),
    ("3", "Product/category/seller revenue uses item price", "`price` and `payment_value` unchanged; separate `items_total`, `freight_total`, `payment_total`"),
    ("4", "Latest review per order", "`is_latest_review`, `flag_review_id_shared`, `flag_order_multiple_reviews`; all rows kept"),
    ("5", "Geolocation: one row per zip prefix", "Duplicates removed; median lat/lng, most common city/state"),
    ("6", "Add 2 missing translations", "`pc_gamer`, `portable_kitchen_and_food_preparers` (+ `unknown`)"),
    ("7", "Flag bad timelines", "3 flags + `exclude_from_delivery_stage`; dates unchanged"),
    ("8", "Missing category -> unknown; 0 g -> missing", "`flag_category_missing`, `flag_weight_zero`, `product_weight_g_original`"),
    ("DQ-16", "Keep zero-value payments", "`flag_zero_value`; exclude from payment-type counts only"),
    ("DQ-17", "0 installments -> 1", "`payment_installments_original`, `flag_installments_corrected`"),
    ("DQ-18", "Shipping limit after 2018 -> NaT", "`shipping_limit_date_original`, `flag_shipping_limit_invalid`"),
    ("DQ-08", "Keep incomplete products", "All rows kept; products with no weight listed in Section 4"),
    ("DQ-19", "Keep payment values; flag mismatches", "`payment_diff`, `payment_mismatch` (over/under/none; empty if not comparable)"),
]


def write_report(raw: dict, clean: dict, hashes: dict, no_weight: pd.DataFrame) -> None:
    n_pass = sum(c["result"] == "PASS" for c in CHECKS)
    tables = [{"table": t, "raw rows": len(raw[t]), "clean rows": len(clean[t]),
               "raw columns": raw[t].shape[1], "clean columns": clean[t].shape[1],
               "output file": f"data/processed/{OUTPUT_FILES[t]}"} for t in RAW_FILES]
    decisions = [{"#": a, "decision": b, "implementation": c} for a, b, c in DECISIONS]
    hash_rows = [{"file": RAW_FILES[t], "sha256": hashes[t]} for t in RAW_FILES]
    nw_rows = [{"product_id": r.product_id, "category": r.product_category_name,
                "reason": r.reason} for r in no_weight.itertuples()]

    text = "\n".join([
        "# Data Cleaning Report (Module 2)", "",
        "Generated by `src/clean_data.py`. Re-run the script instead of editing this file.", "",
        "## 1. Run information", "",
        f"- Run at: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Python {platform.python_version()}, pandas {pd.__version__}, numpy {np.__version__}",
        f"- Validation: **{n_pass} of {len(CHECKS)} checks passed**",
        "- Raw files were opened read-only. SHA-256 hashes were compared before and after (Section 8).",
        "- No rows were removed from any table except geolocation (Decision 5).", "",
        "## 2. Tables", "", md_table(tables, list(tables[0])), "",
        "## 3. Decisions implemented", "", md_table(decisions, ["#", "decision", "implementation"]), "",
        "## 4. Products with no weight after cleaning (DQ-08)", "",
        md_table(nw_rows, ["product_id", "category", "reason"]), "",
        "## 5. Count clarification vs the Module 1 report", "",
        "- DQ-08: 611 products have at least one missing value in the raw data "
        "(610 missing all category info + 1 missing only weight/dimensions). "
        "`data_quality_report.md` was not edited.", "",
        "## 6. Cleaning log", "",
        md_table(LOG, ["step", "table", "operation", "rows_affected", "note"]), "",
        "## 7. Validation checks", "",
        md_table(CHECKS, ["check", "expected", "actual", "result"]), "",
        "## 8. Raw file hashes (SHA-256)", "", md_table(hash_rows, ["file", "sha256"]), "",
        "## 9. Loading the cleaned files", "",
        "```python",
        "import sys; sys.path.append(str(ROOT / 'src'))",
        "from clean_data import load_processed",
        "orders = load_processed('orders')",
        "```", "",
    ])
    REPORT_PATH.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean the raw Olist data.")
    parser.add_argument("--overwrite", action="store_true",
                        help="replace existing output files (only after approval)")
    args = parser.parse_args(argv)
    LOG.clear()
    CHECKS.clear()

    outputs = [PROCESSED / f for f in OUTPUT_FILES.values()] + [LOG_PATH, REPORT_PATH]
    existing = [p for p in outputs if p.exists()]
    if existing and not args.overwrite:
        print("Stopped: these output files already exist. Nothing was changed.")
        for p in existing:
            print("  ", p.relative_to(ROOT))
        print("Re-run with --overwrite only if you have approved replacing them.")
        return 1

    raw, hashes_before = load_raw()

    print("Cleaning...")
    geolocation = clean_geolocation(raw["geolocation"])
    translation = clean_translation(raw["translation"])
    products, no_weight = clean_products(raw["products"], translation)
    customers = attach_coordinates(raw["customers"], "customers", "customer",
                                   geolocation, EXPECTED["customers_no_geo"])
    sellers = attach_coordinates(raw["sellers"], "sellers", "seller",
                                 geolocation, EXPECTED["sellers_no_geo"])
    orders = clean_orders(raw["orders"])
    items = clean_items(raw["order_items"])
    payments = clean_payments(raw["order_payments"], raw["orders"])
    reviews = clean_reviews(raw["order_reviews"])
    orders = add_order_summaries(orders, items, payments)

    clean = {"orders": orders, "customers": customers, "order_items": items,
             "order_payments": payments, "order_reviews": reviews, "products": products,
             "sellers": sellers, "geolocation": geolocation, "translation": translation}
    clean = {t: df.sort_values(PRIMARY_KEYS[t], kind="mergesort").reset_index(drop=True)
             for t, df in clean.items()}
    validate(raw, clean)

    failed = [c for c in CHECKS if c["result"] == "FAIL"]
    if failed:
        print(f"\n{len(failed)} check(s) FAILED. Nothing was written.")
        for c in failed:
            print(f"  - {c['check']}: expected {c['expected']}, got {c['actual']}")
        return 1

    print("All checks passed. Writing outputs...")
    write_outputs(clean)
    check_roundtrip(clean)
    hashes_after = {t: file_hash(RAW / f) for t, f in RAW_FILES.items()}
    for t, fname in RAW_FILES.items():
        check(f"raw file unchanged: {fname}", hashes_after[t][:12], hashes_before[t][:12])

    REPORTS.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(LOG).to_csv(LOG_PATH, index=False, encoding="utf-8")
    write_report(raw, clean, hashes_before, no_weight)

    failed = [c for c in CHECKS if c["result"] == "FAIL"]
    print(f"\nChecks passed: {len(CHECKS) - len(failed)} of {len(CHECKS)}")
    for c in failed:
        print(f"  FAILED - {c['check']}: expected {c['expected']}, got {c['actual']}")
    print(f"Log:    {LOG_PATH.relative_to(ROOT)}")
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())