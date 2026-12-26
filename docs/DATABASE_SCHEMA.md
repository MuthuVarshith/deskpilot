# Database schema

Owner of: tables. Event meaning is in EVENT_LOG_AND_RECOVERY.md.

SQLite, one file per Windows user under `%LOCALAPPDATA%\DeskPilot`. SQLAlchemy 2 with Alembic migrations. The core is the only writer.

## 1. Relationships

```mermaid
erDiagram
    TASKS ||--o{ EVENTS : "history"
    TASKS ||--o{ OPERATIONS : "contains"
    OPERATIONS ||--o{ EVENTS : "derived from"
    OPERATIONS ||--o{ APPROVALS : "asks for"
    APPROVALS ||--o| APPROVAL_USES : "used once"
    EVENTS ||--o{ PAYLOAD_VALUES : "refers to"
    TASKS ||--o{ OUTBOUND_AUDIT : "model requests"
    MCP_SERVERS ||--o{ MCP_TOOL_SNAPSHOTS : "offers"
    APPLICATIONS ||--o{ APP_CAPABILITIES : "supports"
    EVENTS {
        text event_id UK
        text task_id FK
        text operation_id
        int seq
        text event_type
        text payload
        text prev_hash
        text hash
    }
    OPERATIONS {
        text operation_id PK
        text state
        text effect_key
        int effect_generation
        int last_seq
    }
```

EVENTS is the source of truth. TASKS, OPERATIONS and APPROVALS are projections, rebuilt from it. PAYLOAD_VALUES, OUTBOUND_AUDIT, the MCP tables and the application tables hold their own data.

## 2. Phase 1 tables

```sql
CREATE TABLE tasks (
  task_id     TEXT PRIMARY KEY,
  status      TEXT NOT NULL CHECK (status IN
              ('RUNNING','PAUSED','COMPLETE','PARTIAL','FAILED','BLOCKED','UNCERTAIN','LOCKED')),
  last_seq    INTEGER NOT NULL
) STRICT;

CREATE TABLE events (
  position       INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id       TEXT NOT NULL UNIQUE,
  task_id        TEXT NOT NULL,
  operation_id   TEXT,
  seq            INTEGER NOT NULL CHECK (seq >= 1),
  event_type     TEXT NOT NULL,
  schema_version INTEGER NOT NULL,
  occurred_at    TEXT NOT NULL,
  launch_id      TEXT NOT NULL,
  payload        TEXT NOT NULL CHECK (json_valid(payload)),
  prev_hash      TEXT,
  hash           TEXT NOT NULL,
  UNIQUE (task_id, seq),
  CHECK ((seq = 1) = (prev_hash IS NULL))
) STRICT;

CREATE INDEX events_by_operation ON events (operation_id, seq);

CREATE TRIGGER events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;

-- INSERT OR REPLACE would otherwise delete a row without firing the trigger above.
CREATE TRIGGER events_no_replace BEFORE INSERT ON events
WHEN EXISTS (SELECT 1 FROM events
             WHERE event_id = NEW.event_id
                OR position = NEW.position
                OR (task_id = NEW.task_id AND seq = NEW.seq))
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;

CREATE TABLE payload_values (
  value_ref   TEXT PRIMARY KEY,
  task_id     TEXT NOT NULL,
  sensitivity TEXT NOT NULL CHECK (sensitivity IN ('INTERNAL','PERSONAL')),
  value       TEXT NOT NULL,
  expires_at  TEXT
) STRICT;

CREATE TABLE operations (
  operation_id      TEXT PRIMARY KEY,
  task_id           TEXT NOT NULL REFERENCES tasks(task_id),
  tool              TEXT NOT NULL,
  effect_kind       TEXT NOT NULL CHECK (effect_kind IN ('READ','CREATE','UPDATE','DELETE','SEND')),
  effect_key        TEXT NOT NULL,
  effect_generation INTEGER NOT NULL DEFAULT 1,
  state             TEXT NOT NULL,
  risk              TEXT,
  route             TEXT,
  fingerprint       TEXT,
  dispatch_status   TEXT NOT NULL DEFAULT 'NOT_SENT',
  grade             TEXT CHECK (grade IN ('A','B','C','D')),
  last_seq          INTEGER NOT NULL,
  CHECK (state <> 'VERIFIED' OR (grade IS NOT NULL AND grade IN ('A','B')))
) STRICT;

-- One live create or send for each effect.
CREATE UNIQUE INDEX one_live_effect ON operations (effect_key, effect_generation)
  WHERE effect_kind IN ('CREATE','SEND')
    AND state NOT IN ('DENIED','CANCELLED','FAILED');

CREATE TABLE approvals (
  approval_id  TEXT PRIMARY KEY,
  operation_id TEXT NOT NULL REFERENCES operations(operation_id),
  fingerprint  TEXT NOT NULL,
  launch_id    TEXT NOT NULL,
  status       TEXT NOT NULL,
  expires_at   TEXT NOT NULL
) STRICT;

CREATE TABLE approval_uses (
  approval_id  TEXT PRIMARY KEY REFERENCES approvals(approval_id),
  operation_id TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE outbound_audit (
  request_id    TEXT PRIMARY KEY,
  task_id       TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  provider      TEXT NOT NULL,
  model         TEXT NOT NULL,
  decision      TEXT NOT NULL CHECK (decision IN ('SEND','BLOCK')),
  labels        TEXT NOT NULL CHECK (json_valid(labels)),
  placeholders  TEXT NOT NULL CHECK (json_valid(placeholders)),
  bytes_out     INTEGER NOT NULL,
  masked_body   TEXT,
  content_hmac  TEXT NOT NULL,
  outcome       TEXT
) STRICT;

CREATE TABLE applications (
  app_id   TEXT PRIMARY KEY,
  identity TEXT NOT NULL CHECK (json_valid(identity))
) STRICT;

CREATE TABLE app_capabilities (
  app_id       TEXT NOT NULL REFERENCES applications(app_id),
  app_version  TEXT NOT NULL,
  route        TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('CONFIRMED','FAILED','NOT_REPORTED','UNTESTED')),
  best_grade   TEXT CHECK (best_grade IN ('A','B','C','D')),
  detail       TEXT NOT NULL CHECK (json_valid(detail)),
  checked_at   TEXT,
  PRIMARY KEY (app_id, app_version, route)
) STRICT;

CREATE TABLE mcp_servers (
  server_id   TEXT PRIMARY KEY,
  identity    TEXT NOT NULL CHECK (json_valid(identity)),
  status      TEXT NOT NULL CHECK (status IN ('APPROVED','REVOKED')),
  approved_at TEXT NOT NULL
) STRICT;

CREATE TABLE mcp_tool_snapshots (
  server_id   TEXT NOT NULL REFERENCES mcp_servers(server_id),
  tool_name   TEXT NOT NULL,
  schema_hash TEXT NOT NULL,
  definition  TEXT NOT NULL CHECK (json_valid(definition)),
  status      TEXT NOT NULL CHECK (status IN ('UNREVIEWED','ALLOWED','BLOCKED')),
  risk        TEXT CHECK (risk IN ('LOW','MEDIUM','HIGH')),
  PRIMARY KEY (server_id, tool_name, schema_hash)
) STRICT;

-- A finished task that can be repeated. The newest version counts. No approval is kept here.
CREATE TABLE saved_tasks (
  saved_id   TEXT NOT NULL,
  version    INTEGER NOT NULL CHECK (version >= 1),
  name       TEXT NOT NULL,
  request    TEXT NOT NULL,
  inputs     TEXT NOT NULL CHECK (json_valid(inputs)),
  steps      TEXT NOT NULL CHECK (json_valid(steps)),
  task_id    TEXT,
  created_at TEXT NOT NULL,
  by_itself  INTEGER NOT NULL DEFAULT 0 CHECK (by_itself IN (0,1)),
  used_at    TEXT,
  PRIMARY KEY (saved_id, version)
) STRICT;

-- What the person said DeskPilot should do differently.
CREATE TABLE lessons (
  lesson_id  TEXT PRIMARY KEY,
  saved_id   TEXT,
  lesson     TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;

-- What the person switched on or off in the panel.
CREATE TABLE settings (
  name  TEXT PRIMARY KEY,
  value TEXT NOT NULL CHECK (json_valid(value))
) STRICT;
```

The unique index and `approval_uses` make two safety rules hold in the database, even if the Python code has a mistake. The hash covers every event field except `position` and `hash`.

`by_itself` is 1 for a saved task that DeskPilot kept without being asked, and `used_at` is when it was last repeated. Only such a one makes room when the list is full (SYSTEM_ARCHITECTURE.md, section 6). `settings` holds one row so far, `save_by_itself`. No row means that it is on. Migration 0003 adds these to an existing database, where every saved task was chosen by the user.

The core writes the outbound audit row when the gateway asks, so there is still one writer. The gateway does not send until the core confirms it.

## 3. Later tables

App notes come with the later rounds; provider settings, probe results and usage with Phase 2; the screen-capture audit with the first use of vision. They are named now and defined when built.

## 4. Test lab data

The mock CRM, mail and task systems have their own files. The truth record has another. None is reachable from DeskPilot's database.

## 5. Retention (proposed defaults)

| Data | Kept |
| --- | --- |
| Personal values | 30 days after the task ends, or until deleted |
| Masked outbound content | 30 days |
| Events | Until the user deletes the task history |

Deleting a whole task's history removes its events through a maintenance step that drops and recreates the triggers, in one transaction, and only when the user asks. Deleted data can remain in unused database pages, so `secure_delete` is turned on and the file is compacted afterwards. Copies in backups made by other software are outside DeskPilot's control.
