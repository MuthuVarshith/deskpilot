"""Tasks that DeskPilot saves by itself, and the switch for it. A new database already has them from
schema.sql. What an older one holds was saved by the person."""

from pathlib import Path

from alembic import op

from deskpilot.core.db.engine import statements

revision = "0003"
down_revision = "0002"


def upgrade():
    conn = op.get_bind()
    have = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(saved_tasks)")}
    for name, kind in (("by_itself", "INTEGER NOT NULL DEFAULT 0 CHECK (by_itself IN (0,1))"),
                       ("used_at", "TEXT")):
        if name not in have:
            conn.exec_driver_sql(f"ALTER TABLE saved_tasks ADD COLUMN {name} {kind}")
    if conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name = 'settings'").first():
        return
    schema = Path(__file__).resolve().parents[2] / "schema.sql"
    for s in statements(schema.read_text(encoding="utf-8")):
        if "CREATE TABLE settings (" in s:
            conn.exec_driver_sql(s)
