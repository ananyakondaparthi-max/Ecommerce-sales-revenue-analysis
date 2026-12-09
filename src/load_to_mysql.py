"""Load the processed Olist CSVs into MySQL (Module 3).

Usage (from the project root):
    venv\\Scripts\\python.exe src\\load_to_mysql.py --sample 500   # linked sample, verify, then ROLL BACK
    venv\\Scripts\\python.exe src\\load_to_mysql.py --full         # everything, verify, COMMIT only if all checks pass

Safety:
- Reads processed data via clean_data.load_processed(); never writes or changes any file.
- Stops if any processed CSV differs from the Module 3 baseline (SHA-256 from inspection Cell 2).
- Stops if any target table already has rows.
- One transaction: any error or failed check rolls everything back.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from decimal import Decimal

import pandas as pd
from sqlalchemy import text

from clean_data import load_processed
from db_utils import PROJECT_ROOT, get_engine

PROCESSED = PROJECT_ROOT / "data" / "processed"
BATCH = 5_000

BASELINE_SHA256 = {
    "category_translation_clean.csv": "9c54be99724864ec07c209c926e50bdefbb968223bb82235143fb0839909f19a",
    "customers_clean.csv":            "40a884037cc6f0bf1534fed3ac58527dedb52291f7cec211f4f5cb93b66acb2b",
    "geolocation_clean.csv":          "f00f3eae4faa0aa78b3687420aae8b740eaf1448fc58c0816161500fe7fae671",
    "order_items_clean.csv":          "c47d4134784f29a98a66963624974ea3f6af161b4af12536abdadb4c04299328",
    "order_payments_clean.csv":       "a49dbe79e1508b7f494e2e426931597557ff3c97fb0e8ab104d5472e069c5663",
    "order_reviews_clean.csv":        "7f81dfd7f0df73253c1842bb8d3b2b856b6aabe6ec574bdb009c414612e511e3",
    "orders_clean.csv":               "120104308db2aa59003346fdccf45365ab00c0a833f4facdaf728b61f7d7de7d",
    "products_clean.csv":             "1ca94aba05b6ecc76bf2fd08dc33957ac2cc5f480ab5048a7ac89363f6f14182",
    "sellers_clean.csv":              "1d515b942ba2cfe6b89fc977a3c88c9a2340aeb19bba98a4a88898bdbccfdc95",
}

S, B, I, M, F, D = "str", "bool", "int", "money", "float", "datetime"
FLAGS6 = ["flag_carrier_before_purchase", "flag_delivered_before_carrier", "flag_canceled_with_delivery",
          "flag_delivered_missing_approval", "flag_delivered_missing_carrier", "flag_delivered_missing_delivery"]

# (clean_data dataset, MySQL table, [(column, kind)]) in foreign-key load order
SPEC = [
    ("translation", "category_translation",
     [("product_category_name", S), ("product_category_name_english", S), ("is_manual_translation", B)]),
    ("geolocation", "geolocation",
     [("geolocation_zip_code_prefix", S), ("geolocation_lat", F), ("geolocation_lng", F),
      ("n_points", I), ("geolocation_city", S), ("geolocation_state", S)]),
    ("customers", "customers",
     [("customer_id", S), ("customer_unique_id", S), ("customer_zip_code_prefix", S), ("customer_city", S),
      ("customer_state", S), ("customer_lat", F), ("customer_lng", F), ("flag_geo_missing", B)]),
    ("sellers", "sellers",
     [("seller_id", S), ("seller_zip_code_prefix", S), ("seller_city", S), ("seller_state", S),
      ("seller_lat", F), ("seller_lng", F), ("flag_geo_missing", B)]),
    ("products", "products",
     [("product_id", S), ("product_category_name", S), ("product_name_length", I),
      ("product_description_length", I), ("product_photos_qty", I), ("product_weight_g", I),
      ("product_length_cm", I), ("product_height_cm", I), ("product_width_cm", I),
      ("flag_category_missing", B), ("product_weight_g_original", I), ("flag_weight_zero", B),
      ("product_category_name_english", S)]),
    ("orders", "orders",
     [("order_id", S), ("customer_id", S), ("order_status", S), ("order_purchase_timestamp", D),
      ("order_approved_at", D), ("order_delivered_carrier_date", D), ("order_delivered_customer_date", D),
      ("order_estimated_delivery_date", D), ("purchase_month", S), ("in_trend_window", B),
      ("is_revenue_order", B), *[(f, B) for f in FLAGS6], ("exclude_from_delivery_stage", B),
      ("n_items", I), ("items_total", M), ("freight_total", M), ("n_payments", I), ("payment_total", M),
      ("has_items", B), ("has_payment", B), ("payment_diff", M), ("payment_mismatch", S)]),
    ("order_items", "order_items",
     [("order_id", S), ("order_item_id", I), ("product_id", S), ("seller_id", S), ("shipping_limit_date", D),
      ("price", M), ("freight_value", M), ("shipping_limit_date_original", D),
      ("flag_shipping_limit_invalid", B)]),
    ("order_payments", "order_payments",
     [("order_id", S), ("payment_sequential", I), ("payment_type", S), ("payment_installments", I),
      ("payment_value", M), ("flag_zero_value", B), ("payment_installments_original", I),
      ("flag_installments_corrected", B)]),
    ("order_reviews", "order_reviews",
     [("review_id", S), ("order_id", S), ("review_score", I), ("review_comment_title", S),
      ("review_comment_message", S), ("review_creation_date", D), ("review_answer_timestamp", D),
      ("is_latest_review", B), ("flag_review_id_shared", B), ("flag_order_multiple_reviews", B)]),
]


def check_hashes() -> None:
    bad = []
    for name, expected in BASELINE_SHA256.items():
        f = PROCESSED / name
        actual = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else "MISSING"
        if actual != expected:
            bad.append(name)
    if bad:
        sys.exit(f"STOP: processed CSVs differ from the Module 3 baseline: {bad}. Nothing was loaded.")
    print("CSV fingerprints match the baseline.")


def convert(s: pd.Series, kind: str, name: str) -> list:
    """Turn a pandas column into plain Python values; missing values become None (SQL NULL)."""
    if kind == D:
        if not pd.api.types.is_datetime64_any_dtype(s):
            s = pd.to_datetime(s, format="ISO8601")  # accepts 'YYYY-MM-DD' and 'YYYY-MM-DD HH:MM:SS'
        return [None if pd.isna(v) else v.to_pydatetime() for v in s]
    if kind == B:
        if not pd.api.types.is_bool_dtype(s):
            raise TypeError(f"{name}: expected bool dtype, got {s.dtype}")
        return [bool(v) for v in s]
    out = []
    for v in s:
        if pd.isna(v):
            out.append(None)
        elif kind == S:
            out.append(str(v))
        elif kind == F:
            out.append(float(v))
        elif kind == I:
            if float(v) != int(v):
                raise ValueError(f"{name}: non-integer value {v!r}")
            out.append(int(v))
        elif kind == M:
            d = Decimal(f"{float(v):.2f}")
            if abs(float(d) - float(v)) > 1e-6:
                raise ValueError(f"{name}: more than 2 decimals in {v!r}")
            out.append(d)
        else:
            raise ValueError(f"unknown kind {kind}")
    return out


def prepare(df: pd.DataFrame, table: str, kinds: list[tuple[str, str]]) -> dict[str, list]:
    expected, actual = {c for c, _ in kinds}, set(df.columns)
    if expected != actual:
        sys.exit(f"STOP: {table} columns differ from the schema. missing={sorted(expected - actual)} "
                 f"extra={sorted(actual - expected)}")
    return {c: convert(df[c], k, f"{table}.{c}") for c, k in kinds}


def select_sample(frames: dict[str, pd.DataFrame], n: int, seed: int = 42) -> dict[str, pd.DataFrame]:
    """A random set of orders plus every row they link to, so all foreign keys stay valid."""
    o = frames["orders"].sample(n=min(n, len(frames["orders"])), random_state=seed)
    ids = set(o["order_id"])
    items = frames["order_items"][frames["order_items"]["order_id"].isin(ids)]
    out = dict(frames)
    out["orders"] = o
    out["customers"] = frames["customers"][frames["customers"]["customer_id"].isin(set(o["customer_id"]))]
    out["order_items"] = items
    out["products"] = frames["products"][frames["products"]["product_id"].isin(set(items["product_id"]))]
    out["sellers"] = frames["sellers"][frames["sellers"]["seller_id"].isin(set(items["seller_id"]))]
    out["order_payments"] = frames["order_payments"][frames["order_payments"]["order_id"].isin(ids)]
    out["order_reviews"] = frames["order_reviews"][frames["order_reviews"]["order_id"].isin(ids)]
    out["geolocation"] = frames["geolocation"].head(1_000)
    return out  # translation: all 74 rows


def require_empty(conn) -> None:
    for _, table, _ in SPEC:
        n = conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one()
        if n:
            sys.exit(f"STOP: table {table} already has {n:,} rows. Nothing was loaded.")
    print("All 9 tables exist and are empty.")


def insert(conn, table: str, cols: dict[str, list]) -> int:
    names = list(cols)
    sql = text(f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in names)}) "
               f"VALUES ({', '.join(':' + c for c in names)})")
    n = len(cols[names[0]])
    for start in range(0, n, BATCH):
        stop = min(start + BATCH, n)
        conn.execute(sql, [{c: cols[c][i] for c in names} for i in range(start, stop)])
    return n


def verify(conn, table: str, kinds: list[tuple[str, str]], cols: dict[str, list]) -> list[str]:
    """Compare MySQL with the prepared values: row count, non-null count, and a sum/length/min-max per column."""
    problems = []
    n = len(next(iter(cols.values())))
    n_db = conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one()
    if n_db != n:
        problems.append(f"{table}: rows {n_db:,} in MySQL vs {n:,} expected")
    for c, kind in kinds:
        vals = [v for v in cols[c] if v is not None]
        if kind in (I, M, B, F):
            q = f"COUNT(`{c}`), SUM(`{c}`)"
            exp = [len(vals), sum(int(v) if kind == B else v for v in vals) if vals else None]
        elif kind == S:
            q = f"COUNT(`{c}`), SUM(CHAR_LENGTH(`{c}`))"
            exp = [len(vals), sum(len(v) for v in vals) if vals else None]
        else:  # datetime
            q = f"COUNT(`{c}`), MIN(`{c}`), MAX(`{c}`)"
            exp = [len(vals), min(vals) if vals else None, max(vals) if vals else None]
        got = list(conn.execute(text(f"SELECT {q} FROM `{table}`")).one())
        if kind == F and got[1] is not None and exp[1] is not None:
            same = got[0] == exp[0] and abs(float(got[1]) - exp[1]) <= 1e-9 * max(1.0, abs(exp[1]))
        else:
            same = got == exp
        if not same:
            problems.append(f"{table}.{c}: MySQL {got} vs expected {exp}")
    return problems


def extra_checks(conn) -> list[str]:
    latest = conn.execute(text("SELECT COUNT(*) FROM order_reviews WHERE is_latest_review")).scalar_one()
    orders = conn.execute(text("SELECT COUNT(DISTINCT order_id) FROM order_reviews")).scalar_one()
    return [] if latest == orders else [f"latest reviews {latest:,} vs reviewed orders {orders:,}"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sample", type=int, metavar="N_ORDERS", help="load a linked sample, verify, roll back")
    mode.add_argument("--full", action="store_true", help="load everything, verify, commit if all checks pass")
    args = ap.parse_args()
    if args.sample is not None and args.sample < 1:
        sys.exit("--sample must be at least 1")

    check_hashes()
    frames = {ds: load_processed(ds) for ds, _, _ in SPEC}
    if args.sample is not None:
        frames = select_sample(frames, args.sample)
    prepared = [(table, kinds, prepare(frames[ds], table, kinds)) for ds, table, kinds in SPEC]

    engine = get_engine()
    with engine.connect() as conn:  # one transaction; leaving the block without commit = rollback
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
        print(f"Connected: MySQL {version} | database={db} | user={user}")
        require_empty(conn)
        for table, _, cols in prepared:
            print(f"  inserted {insert(conn, table, cols):>7,} rows into {table}")
        problems = [p for table, kinds, cols in prepared for p in verify(conn, table, kinds, cols)]
        problems += extra_checks(conn)

        if problems:
            conn.rollback()
            print("\nCHECKS FAILED - everything rolled back:")
            print("\n".join(f"  - {p}" for p in problems))
            sys.exit(1)
        if args.sample is not None:
            conn.rollback()
            print("\nAll checks passed on the sample. ROLLED BACK as planned - tables are empty again.")
        else:
            conn.commit()
            print("\nAll checks passed. COMMITTED.")


if __name__ == "__main__":
    main()