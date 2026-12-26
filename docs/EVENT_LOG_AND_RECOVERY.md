# Event log and crash recovery

Owner of: events, replay, durability and recovery. State names come from ACTION_EXECUTION_CONTRACT.md. Table definitions are in DATABASE_SCHEMA.md.

## 1. Rules

- The log is append-only. Database triggers refuse updates and deletes.
- Only the core process writes it.
- Current state is always derived. Projection tables are a cache that can be deleted and rebuilt.
- Every state change and its event are saved in one `BEGIN IMMEDIATE` transaction.
- No event contains a credential, a password, or a value labelled SECRET or UNKNOWN.

## 2. Event record

| Field | Use |
| --- | --- |
| `event_id` | UUID, unique |
| `task_id` | The task |
| `operation_id` | The action, empty for task-level events |
| `seq` | Starts at 1 for each task, with no gaps |
| `event_type`, `schema_version` | Selects the payload model |
| `occurred_at` | UTC time, for people. Order comes from `seq`, never from the clock |
| `launch_id` | Which run of DeskPilot wrote it |
| `payload` | Validated JSON |
| `prev_hash`, `hash` | Links to the previous event of the same task |

## 3. Event types

The state column shows what replay sets. “None” means the event is a record only.

| Event | State | Main payload |
| --- | --- | --- |
| TASK_CREATED | task: RUNNING | Request reference, limits |
| WORDS_ADDED | None | Reference to what the user said while the task was running, masked like the request. Refused once the task has finished |
| ACTION_PROPOSED | PROPOSED | The proposal, with personal values as references |
| ACTION_VALIDATED* | VALIDATED or DENIED | Result, failed checks |
| POLICY_EVALUATED | APPROVED, DENIED or None | ALLOW, DENY or ASK, risk, route, policy version |
| PROPOSAL_REFUSED* | None | Reason, registered tool name, the operation that already covers it. No proposal text |
| APPROVAL_REQUESTED | AWAITING_APPROVAL, or None when asking again after an expiry | Fingerprint, expiry |
| APPROVAL_GRANTED | APPROVED | Approval ID, fingerprint, launch ID |
| APPROVAL_REJECTED | DENIED | Approval ID |
| APPROVAL_EXPIRED* | None | Followed by APPROVAL_REQUESTED or ACTION_CANCELLED |
| ACTION_INTENT_COMMITTED | INTENT_COMMITTED | Effect key, idempotency key reference |
| DISPATCH_STARTED | DISPATCH_STARTED | Worker, Stop number, used approval ID |
| DRIVER_RETURNED | DRIVER_RETURNED | What the driver reported |
| VERIFICATION_STARTED | VERIFICATION_PENDING | Mode INITIAL or RECONCILE, read route |
| ACTION_VERIFIED | VERIFIED | Grade, observed values, verifier |
| ACTION_FAILED | FAILED | Grade, `effect` ABSENT, WRONG_VALUES or DUPLICATED |
| ACTION_UNCERTAIN | UNCERTAIN | Grade, what is missing |
| ACTION_CANCELLED | CANCELLED | Reason: STOP, DEADLINE, CHANGED or RESTART |
| UNCERTAIN_ACKNOWLEDGED* | None | Who, and what they reported |
| STOP_REQUESTED*, STOP_ACKNOWLEDGED*, STOP_CLEARED* | None | Stop number, per-worker result |
| WORKER_TERMINATED* | None | Worker, reason, whether an action was in flight |
| LEASE_CHANGED* | None | Holder of the desktop, or released |
| MODEL_REQUEST_SENT*, MODEL_REQUEST_BLOCKED* | None | Reference to the outbound audit row |
| SECURITY_VIOLATION* | None | Rule, source |
| RECOVERY_STARTED*, RECOVERY_COMPLETED* | None | Counts by outcome |
| TASK_COMPLETED | task: finished | COMPLETE, PARTIAL, FAILED, BLOCKED or UNCERTAIN |

\* Added to the list in the revision request, because a state or a requirement had no event to represent it.

TASK_COMPLETED with COMPLETE is refused while any operation is UNCERTAIN or unfinished, or while a refused proposal was never put right. A task that did nothing, or whose last read of something failed, is not COMPLETE. An update that was stopped before sending because the version number was old counts as settled only when a later update to the same object, with exactly the same changes, is VERIFIED. The first version of the harness got this wrong; the evaluation found it.

## 4. Durability settings

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```

`journal_mode` is remembered in the file. The others apply to one connection, so every connection sets them and reads them back. If a value does not match, DeskPilot does not start.

**SQLite version.** WAL mode had a rare corruption bug, called the WAL-reset bug, when two or more connections use one file. SQLite lists it as fixed in 3.51.3, with backports for some older versions ([source](https://www2.sqlite.org/wal.html)). DeskPilot checks the version Python actually loaded, not the Python version, and refuses to start below 3.51.3.

## 5. What this does and does not promise

| Event | Expected result |
| --- | --- |
| DeskPilot crashes or is killed | Saved events survive |
| Windows crashes or loses power | Saved events survive **if** the operating system and drive really flush when asked |
| The drive reports a flush it did not do | The last events can be lost. SQLite [says it cannot detect this](https://www.sqlite.org/atomiccommit.html) |
| The file is on a network drive | Unsupported. WAL does not work over a network filesystem |
| The file is in a synchronised folder | Unsupported, because a sync tool may copy the database and its WAL file at different moments. Data lives under `%LOCALAPPDATA%` |
| The user or malware edits the file | The hash chain shows most accidental damage. It is not protection from someone who can recompute it |

If the final events are lost, DeskPilot may have sent an action that the log does not know about. The effect key and search before create limit the harm for targets that can be searched. For other targets a duplicate is possible.

## 6. Detecting problems

| Problem | How it is found | Response |
| --- | --- | --- |
| Duplicate event | Unique `event_id`, unique `(task_id, seq)` | The insert fails and the transaction is rolled back |
| Missing event in the middle | Gap in `seq`, or a `prev_hash` that does not match | The task is locked; nothing is sent |
| Missing events at the end | **Not detectable from the log alone** | Reconcile against the application before continuing |
| Corrupted payload | Hash mismatch, or the payload model refuses it | The task is locked and shown to the user |
| Unknown event version | No registered model | DeskPilot refuses to open the task |
| Invalid transition | Replay applies the same table as live execution | The task is locked |
| Incomplete action | Last state is not a final one | Section 7 |
| Stale approval | Different launch ID, expired, or fingerprint mismatch | A new approval is requested |

At start-up, `PRAGMA quick_check` runs before replay.

## 7. Recovery after a restart

Recovery finishes before any new action is accepted. The Stop number starts higher than any saved value, and leftover workers from the last launch are confirmed to be gone.

| Last saved state | Was it sent? | Recovery |
| --- | --- | --- |
| PROPOSED, VALIDATED | No | Evaluate again |
| AWAITING_APPROVAL | No | Ask again |
| APPROVED, by a person | No | Ask again |
| APPROVED, by policy | No | Evaluate policy again |
| INTENT_COMMITTED | No | CANCELLED with reason RESTART, then propose again |
| DISPATCH_STARTED | **Unknown** | Reconcile first |
| DRIVER_RETURNED | Yes, or attempted | Reconcile first |
| VERIFICATION_PENDING | Yes, or attempted | Reconcile first |
| UNCERTAIN | Unknown | Reconcile once, then ask the user |
| VERIFIED | Yes | Recheck if a later step depends on it, because someone may have changed it |

Words the user added while the task ran (WORDS_ADDED) are part of the request. After a restart the agent gets all of them again.

The task then compares its remaining plan with the real application before continuing.

## 8. Personal data and an append-only log

Append-only storage conflicts with the user's right to delete their history. The log therefore never contains the personal value itself. It stores a reference and a keyed digest, and the value sits in the `payload_values` table. Deleting that row removes the value and leaves the chain valid.

SECRET values are never stored, even there. If recovery needs one, it is read again from its original source, such as the spreadsheet cell, after checking that the file is unchanged. If the source is gone, the user is asked.
