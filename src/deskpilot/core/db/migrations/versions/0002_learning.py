"""Saved tasks and lessons. A new database already has them from schema.sql."""

from pathlib import Path

from alembic import op

from deskpilot.core.db.engine import statements

revision = "0002"
down_revision = "0001"


def upgrade():
    conn = op.get_bind()
    have = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master")}
    schema = Path(__file__).resolve().parents[2] / "schema.sql"
    for s in statements(schema.read_text(encoding="utf-8")):
        for name in ("saved_tasks", "lessons"):
            if f"CREATE TABLE {name} (" in s and name not in have:
                conn.exec_driver_sql(s)
