"""Database connection helpers for the Olist project (Module 3).

Credentials are read from .env in the project root. Nothing is hard-coded,
and the password is never printed (SQLAlchemy masks it in the engine's repr).
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Engine

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"
REQUIRED = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")


def _settings() -> dict[str, str]:
    if not ENV_FILE.exists():
        raise FileNotFoundError(f"{ENV_FILE} not found - copy .env.example to .env and fill it in.")
    load_dotenv(ENV_FILE)
    missing = [k for k in REQUIRED if not os.getenv(k)]
    if missing:
        raise KeyError(f"Missing values in .env: {missing}")
    return {k: os.environ[k] for k in REQUIRED}


def get_engine(echo: bool = False) -> Engine:
    """Return a SQLAlchemy engine for the project database (PyMySQL driver, utf8mb4)."""
    s = _settings()
    url = URL.create(
        "mysql+pymysql",
        username=s["DB_USER"],
        password=s["DB_PASSWORD"],      # URL.create handles special characters safely
        host=s["DB_HOST"],
        port=int(s["DB_PORT"]),
        database=s["DB_NAME"],
        query={"charset": "utf8mb4"},
    )
    return create_engine(url, echo=echo, pool_pre_ping=True)


def check_connection(engine: Engine | None = None) -> dict:
    """Read-only: return server version, current database and current user."""
    engine = engine or get_engine()
    with engine.connect() as conn:
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
    return {"version": version, "database": db, "user": user}