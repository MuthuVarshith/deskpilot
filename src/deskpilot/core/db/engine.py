"""SQLite connection rules. Mirrors docs/EVENT_LOG_AND_RECOVERY.md section 4."""

# isort: off
import sqlite3
# isort: on
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import StaticPool

MIN_SQLITE = (3, 51, 3)
HERE = Path(__file__).parent


class UnsafeDatabase(Exception):
    pass


def check_sqlite_version(version: tuple[int, ...] = sqlite3.sqlite_version_info) -> None:
    if version < MIN_SQLITE:
        raise UnsafeDatabase(f"SQLite {version} is older than {MIN_SQLITE}")


def open_engine(path: Path) -> Engine:
    check_sqlite_version()
    engine = create_engine(f"sqlite:///{path}", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def on_connect(conn, _):
        conn.isolation_level = None     # we send BEGIN IMMEDIATE ourselves
        wanted = {"journal_mode": "wal", "synchronous": 2, "foreign_keys": 1,
                  "busy_timeout": 5000, "secure_delete": 1}
        settings = {"journal_mode": "WAL", "synchronous": "FULL", "foreign_keys": "ON",
                    "busy_timeout": "5000", "secure_delete": "ON"}
        for name, value in settings.items():
            conn.execute(f"PRAGMA {name} = {value}").fetchall()
        for name, value in wanted.items():
            got = conn.execute(f"PRAGMA {name}").fetchone()[0]
            if got != value:
                raise UnsafeDatabase(f"PRAGMA {name} is {got!r}, wanted {value!r}")

    @event.listens_for(engine, "begin")
    def on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def statements(sql: str):
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""


def migrate(engine: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(HERE / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def quick_check(engine: Engine) -> bool:
    with engine.begin() as conn:
        return conn.execute(text("PRAGMA quick_check")).scalar() == "ok"
