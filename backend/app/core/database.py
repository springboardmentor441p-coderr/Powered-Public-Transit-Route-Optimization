import os

import psycopg
from psycopg.rows import dict_row


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "host=127.0.0.1 port=5432 dbname=routeranker user=postgres",
)


def get_connection():
    """Create a PostgreSQL connection using the configured credentials."""
    return psycopg.connect(
        DATABASE_URL,
        password=os.getenv("DB_PASSWORD"),
        row_factory=dict_row,
        connect_timeout=5,
    )
