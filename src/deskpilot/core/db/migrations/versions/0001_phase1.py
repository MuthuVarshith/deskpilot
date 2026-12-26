"""Phase 1 tables. The SQL is the same text as docs/DATABASE_SCHEMA.md."""

from pathlib import Path

from alembic import op

from deskpilot.core.db.engine import statements

revision = "0001"
down_revision = None


def upgrade():
    conn = op.get_bind()
    schema = Path(__file__).resolve().parents[2] / "schema.sql"
    for s in statements(schema.read_text(encoding="utf-8")):
        conn.exec_driver_sql(s)
