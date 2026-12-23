"""SQLite storage for workflow state, approvals and the audit trail."""
import hashlib
import json
import logging
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .models import AgentReply, Approval, ApprovalInput, WorkflowState

log = logging.getLogger("task_b_agent.audit")

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    workflow_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, status TEXT NOT NULL,
    state TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
    user_id TEXT, request_id TEXT, fingerprint TEXT NOT NULL, reply TEXT,
    PRIMARY KEY (user_id, request_id));
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, workflow_id TEXT NOT NULL,
    booking_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, requested_by TEXT NOT NULL,
    created_at TEXT NOT NULL, payload TEXT NOT NULL, decided_by TEXT, note TEXT);
-- At most one open cancellation request per booking, whoever asks.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_cancellation ON approvals (booking_id)
    WHERE status = 'pending_approval' AND kind = 'cancellation';
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, correlation_id TEXT NOT NULL,
    workflow_id TEXT, actor TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RequestConflict(Exception):
    """A request ID was reused with different content, or is still being processed."""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self._path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:  # commit, or roll back on error
                yield db
        finally:
            db.close()

    # ---- workflows ----
    def save(self, state: WorkflowState) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO workflows VALUES (?,?,?,?,?) ON CONFLICT (workflow_id) DO UPDATE SET "
                "status = excluded.status, state = excluded.state, updated = excluded.updated",
                (state.workflow_id, state.user_id, state.status, state.model_dump_json(), time.time()))

    def load(self, workflow_id: str) -> WorkflowState | None:
        with self._db() as db:
            row = db.execute("SELECT state FROM workflows WHERE workflow_id = ?", (workflow_id,)).fetchone()
        return WorkflowState.model_validate_json(row["state"]) if row else None

    def claim(self, workflow_id: str, expected: str, lease_s: float) -> bool:
        """Mark a workflow as running. Only one caller can win."""
        with self._db() as db:
            cursor = db.execute(
                "UPDATE workflows SET status = 'running', updated = ? WHERE workflow_id = ? AND "
                "((status = ? AND status != 'running') OR (status = 'running' AND updated < ?))",
                (time.time(), workflow_id, expected, time.time() - lease_s))
            return cursor.rowcount == 1

    # ---- duplicate requests ----
    def begin_request(self, user_id: str, request_id: str, content: str) -> AgentReply | None:
        """Reserve a request ID. Returns the earlier reply if this is a repeat."""
        fingerprint = hashlib.sha256(content.encode()).hexdigest()
        with self._db() as db:
            added = db.execute("INSERT OR IGNORE INTO requests VALUES (?,?,?,NULL)",
                               (user_id, request_id, fingerprint)).rowcount
            if added:
                return None
            row = db.execute("SELECT * FROM requests WHERE user_id = ? AND request_id = ?",
                             (user_id, request_id)).fetchone()
        if row["fingerprint"] != fingerprint:
            raise RequestConflict("This request ID was already used for a different message.")
        if row["reply"] is None:
            raise RequestConflict("This request is still being processed.")
        return AgentReply.model_validate_json(row["reply"])

    def finish_request(self, user_id: str, request_id: str, reply: AgentReply | None) -> None:
        """Save the reply, or release the ID if processing crashed."""
        with self._db() as db:
            if reply is None:
                db.execute("DELETE FROM requests WHERE user_id = ? AND request_id = ? AND reply IS NULL",
                           (user_id, request_id))
            else:
                db.execute("UPDATE requests SET reply = ? WHERE user_id = ? AND request_id = ?",
                           (reply.model_dump_json(), user_id, request_id))

    # ---- approvals ----
    def create_approval(self, workflow_id: str, user_id: str, request: ApprovalInput) -> tuple[str, bool]:
        """Returns (approval_id, already_existed). Safe to repeat with the same key."""
        approval_id = f"APR-{uuid.uuid4().hex[:10]}"
        with self._db() as db:
            added = db.execute(
                "INSERT OR IGNORE INTO approvals VALUES (?,?,?,?,?,'pending_approval',?,?,?,NULL,NULL)",
                (approval_id, request.idempotency_key, workflow_id, request.booking_id, request.kind,
                 user_id, _utc_now(), request.model_dump_json())).rowcount
            if added:
                return approval_id, False
            row = db.execute(
                "SELECT approval_id FROM approvals WHERE idempotency_key = ? OR (booking_id = ? AND "
                "kind = 'cancellation' AND status = 'pending_approval') "
                "ORDER BY idempotency_key = ? DESC",
                (request.idempotency_key, request.booking_id, request.idempotency_key)).fetchone()
        return row["approval_id"], True

    def get_approval(self, approval_id: str) -> Approval | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        return self._approval(row) if row else None

    def list_approvals(self, status: str = "pending_approval") -> list[Approval]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM approvals WHERE status = ? ORDER BY created_at", (status,))
            return [self._approval(r) for r in rows]

    def decide_approval(self, approval_id: str, status: str, decided_by: str, note: str) -> bool:
        with self._db() as db:
            return db.execute(
                "UPDATE approvals SET status = ?, decided_by = ?, note = ? "
                "WHERE approval_id = ? AND status = 'pending_approval'",
                (status, decided_by, note, approval_id)).rowcount == 1

    @staticmethod
    def _approval(row: sqlite3.Row) -> Approval:
        fields = {k: row[k] for k in row.keys() if k not in ("payload", "idempotency_key")}
        return Approval(**fields, payload=ApprovalInput.model_validate_json(row["payload"]))

    def workflows_waiting_on(self, approval_id: str) -> list[WorkflowState]:
        with self._db() as db:
            rows = db.execute("SELECT state FROM workflows WHERE status = 'pending_approval'").fetchall()
        states = [WorkflowState.model_validate_json(r["state"]) for r in rows]
        return [s for s in states if s.reply and s.reply.approval_id == approval_id]

    # ---- audit ----
    def audit(self, correlation_id: str, workflow_id: str | None, actor: str, event: str, **detail) -> None:
        """Append an event. Callers pass codes and IDs only, never message text or personal data."""
        entry = {"at": _utc_now(), "correlation_id": correlation_id, "workflow_id": workflow_id,
                 "actor": actor, "event": event, "detail": detail}
        with self._db() as db:
            db.execute("INSERT INTO audit (at, correlation_id, workflow_id, actor, event, detail) "
                       "VALUES (?,?,?,?,?,?)", (entry["at"], correlation_id, workflow_id, actor, event,
                                                json.dumps(detail)))
        log.info(json.dumps(entry))

    def audit_events_for_booking(self, booking_id: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute(
                "SELECT a.*, w.user_id AS workflow_user FROM audit a JOIN workflows w USING (workflow_id) "
                "WHERE json_extract(w.state, '$.booking_id') = ? ORDER BY a.id", (booking_id,))
            return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    def llm_usage(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT detail FROM audit WHERE event = 'llm_usage'")
            return [json.loads(r["detail"]) for r in rows]

    def audit_events(self, workflow_id: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM audit WHERE workflow_id = ? ORDER BY id", (workflow_id,))
            return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
