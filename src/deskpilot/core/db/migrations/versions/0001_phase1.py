"""Phase 1 tables. The SQL is the same text as docs/DATABASE_SCHEMA.md."""

import sqlite3
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def statements(sql: str):
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""


def upgrade():
    conn = op.get_bind()
    schema = Path(__file__).resolve().parents[2] / "schema.sql"
    for s in statements(schema.read_text(encoding="utf-8")):
        conn.exec_driver_sql(s)
