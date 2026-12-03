"""
Thin DB connection helper. Swap for your existing portal's DB config/pool
if you already have one -- this is just a standalone stub so the other
files have something to import.
"""

import os
import psycopg2


def get_db_connection():
    return psycopg2.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", 5432),
        dbname=os.environ.get("DB_NAME", "summer_stats"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ.get("DB_PASSWORD", ""),
    )
