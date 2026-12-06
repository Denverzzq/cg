from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

PENDING_TIP_RE = re.compile(r"待审核|审核中|未审核")
EXCLUDED_TIP_RE = re.compile(r"只计一次|不计次|不计入")
APPROVED_TIP_RE = re.compile(r"^(有效|审核有效|审核通过|运动有效)$")


def resolve_status_kind(record: dict[str, Any]) -> str:
    """Mirror frontend resolveStatus(r).kind so backend and UI always agree."""
    tip = str(record.get("tip") or "").strip()
    raw_valid = record.get("isValid")
    if raw_valid is None:
        raw_valid = record.get("isvalid")
    is_valid = str("" if raw_valid is None else raw_valid).strip()

    if PENDING_TIP_RE.search(tip):
        return "pending"
    if is_valid == "1" and EXCLUDED_TIP_RE.search(tip):
        return "excluded"

    raw_count = record.get("validCount")
    count: float | None
    if raw_count is None or str(raw_count).strip() == "":
        count = None
    else:
        try:
            count = float(raw_count)
        except (TypeError, ValueError):
            count = None

    approved = str(record.get("checkStatus") or "").strip() == "1" or bool(APPROVED_TIP_RE.match(tip))
    if is_valid == "1" and count == 0 and approved:
        return "excluded"
    if is_valid == "1" and ((count is not None and count > 0) or (count is None and approved)):
        return "valid"
    if is_valid == "-1":
        return "invalid"
    return "pending"


def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS site_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    student_id TEXT PRIMARY KEY,
    student_name TEXT NOT NULL,
    password_hash TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS terms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    begin_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    odometer REAL NOT NULL,
    geometry_km REAL NOT NULL,
    active_time TEXT NOT NULL,
    duration_sec INTEGER NOT NULL,
    avg_pace TEXT NOT NULL,
    avg_speed REAL NOT NULL,
    step_count INTEGER NOT NULL,
    step_minute INTEGER NOT NULL,
    calorie INTEGER NOT NULL,
    is_valid TEXT NOT NULL,
    check_status TEXT NOT NULL,
    valid_count INTEGER,
    tip TEXT NOT NULL,
    route_issue TEXT,
    source_job_id TEXT,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_records_student_term
    ON records (student_id, term_id, begin_time DESC);

CREATE TABLE IF NOT EXISTS record_audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    observed_at REAL NOT NULL,
    status TEXT NOT NULL,
    tip TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_record
    ON record_audit_events (record_id, id ASC);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    student_id TEXT NOT NULL,
    preview_id TEXT,
    state TEXT NOT NULL,
    distance_km REAL NOT NULL,
    duration_sec INTEGER NOT NULL,
    reference_date TEXT,
    reference_scope TEXT,
    created_at REAL NOT NULL,
    scheduled_at REAL,
    begin_at REAL,
    end_at REAL,
    checked_at REAL,
    message TEXT NOT NULL DEFAULT '',
    review_error TEXT,
    record_id TEXT,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_student_created
    ON jobs (student_id, created_at DESC);

CREATE TABLE IF NOT EXISTS diagnostics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL,
    job_id TEXT,
    record_id TEXT,
    distance_km REAL NOT NULL,
    duration_sec INTEGER NOT NULL,
    step_minute INTEGER NOT NULL,
    geometry_deviation_pct REAL NOT NULL,
    initial_status TEXT NOT NULL,
    latest_status TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""

ACTIVE_TIMING_STATES = ("scheduled", "starting", "running", "uploading")


class Storage:
    def __init__(self, db_path: Path, retention_days: int = 180) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.retention_days = retention_days
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        now = time.time()
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.execute(
                "INSERT OR IGNORE INTO site_meta (key, value) VALUES ('tracking_since', ?)",
                (str(now),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO site_meta (key, value) VALUES ('legacy_submitted_base', '0')"
            )
            self._prune_diagnostics_locked(conn, now)

    def _prune_diagnostics_locked(self, conn: sqlite3.Connection, now: float) -> None:
        cutoff = now - self.retention_days * 86400
        conn.execute("DELETE FROM diagnostics WHERE created_at < ?", (cutoff,))

    # --- Users ---
    def get_user(self, student_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT student_id, student_name, password_hash, is_demo, created_at FROM users WHERE student_id = ?",
                (student_id,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_user(
        self,
        student_id: str,
        student_name: str,
        *,
        password_hash: str | None = None,
        is_demo: bool = False,
    ) -> dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT student_id, student_name FROM users WHERE student_id = ?",
                (student_id,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO users (student_id, student_name, password_hash, is_demo, created_at) VALUES (?, ?, ?, ?, ?)",
                    (student_id, student_name, password_hash, 1 if is_demo else 0, now),
                )
            elif is_demo and password_hash is not None:
                conn.execute(
                    "UPDATE users SET student_name = ?, password_hash = ?, is_demo = 1 WHERE student_id = ?",
                    (student_name, password_hash, student_id),
                )
            return {"student_id": student_id, "student_name": student_name}

    # --- Terms ---
    def ensure_terms(self, terms: list[dict[str, Any]]) -> None:
        with self.connect() as conn:
            for idx, term in enumerate(terms):
                conn.execute(
                    "INSERT OR IGNORE INTO terms (id, name, is_current, sort_order) VALUES (?, ?, ?, ?)",
                    (term["id"], term["name"], 1 if term.get("current") else 0, idx),
                )

    def list_terms(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, name, is_current FROM terms ORDER BY sort_order ASC"
            ).fetchall()
            return [
                {"id": r["id"], "name": r["name"], "current": bool(r["is_current"])}
                for r in rows
            ]

    def get_term(self, term_id: str | None) -> dict[str, Any] | None:
        with self.connect() as conn:
            if term_id:
                row = conn.execute(
                    "SELECT id, name, is_current FROM terms WHERE id = ?", (term_id,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id, name, is_current FROM terms WHERE is_current = 1 ORDER BY sort_order ASC LIMIT 1"
                ).fetchone()
            if not row:
                return None
            return {"id": row["id"], "name": row["name"], "current": bool(row["is_current"])}

    # --- Records & Audit ---
    def count_user_records(self, student_id: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM records WHERE student_id = ?", (student_id,)
            ).fetchone()
            return int(row["c"]) if row else 0

    def insert_record(self, record: dict[str, Any], initial_events: list[dict[str, Any]] | None = None) -> None:
        now = float(record.get("created_at") or time.time())
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO records (
                    id, student_id, term_id, begin_time, end_time, odometer, geometry_km,
                    active_time, duration_sec, avg_pace, avg_speed, step_count, step_minute,
                    calorie, is_valid, check_status, valid_count, tip, route_issue,
                    source_job_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["student_id"],
                    record["term_id"],
                    record["begin_time"],
                    record["end_time"],
                    float(record["odometer"]),
                    float(record.get("geometry_km", record["odometer"])),
                    record["active_time"],
                    int(record["duration_sec"]),
                    record["avg_pace"],
                    float(record["avg_speed"]),
                    int(record["step_count"]),
                    int(record["step_minute"]),
                    int(record["calorie"]),
                    str(record["is_valid"]),
                    str(record["check_status"]),
                    record.get("valid_count"),
                    str(record["tip"]),
                    record.get("route_issue"),
                    record.get("source_job_id"),
                    now,
                ),
            )
            if initial_events:
                existing_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM record_audit_events WHERE record_id = ?",
                    (record["id"],),
                ).fetchone()["c"]
                if existing_count == 0:
                    for ev in initial_events:
                        conn.execute(
                            "INSERT INTO record_audit_events (record_id, student_id, observed_at, status, tip) VALUES (?, ?, ?, ?, ?)",
                            (
                                record["id"],
                                record["student_id"],
                                float(ev["observed_at"]),
                                str(ev["status"]),
                                str(ev["tip"]),
                            ),
                        )

    def update_record_review(
        self,
        record_id: str,
        *,
        is_valid: str,
        check_status: str,
        valid_count: int | None,
        tip: str,
        observed_at: float | None = None,
    ) -> dict[str, Any] | None:
        now = float(observed_at or time.time())
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE records
                SET is_valid = ?, check_status = ?, valid_count = ?, tip = ?
                WHERE id = ?
                """,
                (is_valid, check_status, valid_count, tip, record_id),
            )
            row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
            if not row:
                return None
            rec = self._row_to_record_dict(row)
            status = resolve_status_kind(rec)
            self._append_audit_event_if_changed(conn, record_id, row["student_id"], now, status, tip)
            conn.execute(
                "UPDATE diagnostics SET latest_status = ? WHERE record_id = ?",
                (status, record_id),
            )
            rec["audit"] = self._build_audit_summary(conn, record_id, now)
            return rec

    def _row_to_record_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "termId": row["term_id"],
            "beginTime": row["begin_time"],
            "endTime": row["end_time"],
            "odometer": f"{row['odometer']:.2f}",
            "odometerValue": float(row["odometer"]),
            "geometryKm": float(row["geometry_km"]),
            "activeTime": row["active_time"],
            "durationSec": int(row["duration_sec"]),
            "avgPace": row["avg_pace"],
            "avgSpeed": f"{row['avg_speed']:.2f}",
            "avgSpeedValue": float(row["avg_speed"]),
            "stepCount": int(row["step_count"]),
            "stepMinute": int(row["step_minute"]),
            "calorie": str(row["calorie"]),
            "isValid": str(row["is_valid"]),
            "checkStatus": str(row["check_status"]),
            "validCount": row["valid_count"],
            "tip": str(row["tip"]),
            "routeIssue": row["route_issue"],
            "sourceJobId": row["source_job_id"],
        }

    def _append_audit_event_if_changed(
        self,
        conn: sqlite3.Connection,
        record_id: str,
        student_id: str,
        observed_at: float,
        status: str,
        tip: str,
    ) -> None:
        last = conn.execute(
            "SELECT status, tip FROM record_audit_events WHERE record_id = ? ORDER BY id DESC LIMIT 1",
            (record_id,),
        ).fetchone()
        if last is None or last["status"] != status or last["tip"] != tip:
            conn.execute(
                "INSERT INTO record_audit_events (record_id, student_id, observed_at, status, tip) VALUES (?, ?, ?, ?, ?)",
                (record_id, student_id, observed_at, status, tip),
            )

    def _build_audit_summary(
        self, conn: sqlite3.Connection, record_id: str, last_seen_at: float
    ) -> dict[str, Any]:
        rows = conn.execute(
            "SELECT observed_at, status, tip FROM record_audit_events WHERE record_id = ? ORDER BY id ASC",
            (record_id,),
        ).fetchall()
        events = [
            {"observed_at": float(r["observed_at"]), "status": r["status"], "tip": r["tip"]}
            for r in rows
        ]
        seen_valid = False
        changed_from_valid = False
        for ev in events:
            if ev["status"] == "valid":
                seen_valid = True
            elif seen_valid and ev["status"] == "invalid":
                changed_from_valid = True
        return {
            "available": True,
            "last_seen_at": last_seen_at,
            "changed_from_valid": changed_from_valid,
            "events": events,
        }

    def list_records(
        self,
        student_id: str,
        term_id: str | None = None,
        *,
        record_audit: bool = True,
    ) -> list[dict[str, Any]]:
        now = time.time()
        with self.connect() as conn:
            if term_id:
                rows = conn.execute(
                    "SELECT * FROM records WHERE student_id = ? AND term_id = ? ORDER BY begin_time DESC",
                    (student_id, term_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM records WHERE student_id = ? ORDER BY begin_time DESC",
                    (student_id,),
                ).fetchall()
            result: list[dict[str, Any]] = []
            for row in rows:
                rec = self._row_to_record_dict(row)
                if record_audit:
                    status = resolve_status_kind(rec)
                    self._append_audit_event_if_changed(
                        conn, row["id"], student_id, now, status, rec["tip"]
                    )
                    rec["audit"] = self._build_audit_summary(conn, row["id"], now)
                result.append(rec)
            return result

    def get_record(self, record_id: str, *, include_audit: bool = True) -> dict[str, Any] | None:
        now = time.time()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
            if not row:
                return None
            rec = self._row_to_record_dict(row)
            if include_audit:
                rec["audit"] = self._build_audit_summary(conn, record_id, now)
            return rec

    def count_valid_runs_on_date(self, student_id: str, date_prefix: str) -> int:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE student_id = ? AND begin_time LIKE ?",
                (student_id, f"{date_prefix}%"),
            ).fetchall()
            count = 0
            for row in rows:
                status = resolve_status_kind(self._row_to_record_dict(row))
                if status in {"valid", "pending"}:
                    count += 1
            return count

    # --- Jobs ---
    def create_job(self, job: dict[str, Any]) -> dict[str, Any]:
        now = float(job.get("created_at") or time.time())
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, student_id, preview_id, state, distance_km, duration_sec,
                    reference_date, reference_scope, created_at, scheduled_at,
                    begin_at, end_at, checked_at, message, review_error, record_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job["id"],
                    job["student_id"],
                    job.get("preview_id"),
                    job["state"],
                    float(job["distance_km"]),
                    int(job["duration_sec"]),
                    job.get("reference_date"),
                    job.get("reference_scope"),
                    now,
                    job.get("scheduled_at"),
                    job.get("begin_at"),
                    job.get("end_at"),
                    job.get("checked_at"),
                    str(job.get("message") or ""),
                    job.get("review_error"),
                    job.get("record_id"),
                    now,
                ),
            )
            return self._fetch_job_dict(conn, job["id"])  # type: ignore[return-value]

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_job(job_id)
        allowed = {
            "state",
            "scheduled_at",
            "begin_at",
            "end_at",
            "checked_at",
            "message",
            "review_error",
            "record_id",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        updates["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [job_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", values)
            return self._fetch_job_dict(conn, job_id)

    def _fetch_job_dict(self, conn: sqlite3.Connection, job_id: str) -> dict[str, Any] | None:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        return self._row_to_job_dict(conn, row)

    def _row_to_job_dict(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        rec_obj = None
        if row["record_id"]:
            rec_row = conn.execute(
                "SELECT * FROM records WHERE id = ?", (row["record_id"],)
            ).fetchone()
            if rec_row:
                rec_obj = self._row_to_record_dict(rec_row)
                rec_obj["audit"] = self._build_audit_summary(conn, rec_row["id"], time.time())
        return {
            "id": row["id"],
            "student_id": row["student_id"],
            "state": row["state"],
            "distance_km": float(row["distance_km"]),
            "duration_sec": int(row["duration_sec"]),
            "reference_date": row["reference_date"],
            "reference_scope": row["reference_scope"],
            "created_at": float(row["created_at"]),
            "scheduled_at": float(row["scheduled_at"]) if row["scheduled_at"] is not None else None,
            "begin_at": float(row["begin_at"]) if row["begin_at"] is not None else None,
            "end_at": float(row["end_at"]) if row["end_at"] is not None else None,
            "checked_at": float(row["checked_at"]) if row["checked_at"] is not None else None,
            "message": row["message"],
            "review_error": row["review_error"],
            "record": rec_obj,
        }

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._fetch_job_dict(conn, job_id)

    def get_latest_job_for_user(self, student_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE student_id = ? ORDER BY created_at DESC LIMIT 1",
                (student_id,),
            ).fetchone()
            return self._row_to_job_dict(conn, row) if row else None

    def abort_stale_jobs_on_startup(self) -> int:
        now = time.time()
        placeholders = ",".join("?" for _ in ACTIVE_TIMING_STATES)
        with self.connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE jobs
                SET state = 'failed',
                    message = '服务器重启，任务已中止。',
                    updated_at = ?
                WHERE state IN ({placeholders})
                """,
                [now, *ACTIVE_TIMING_STATES],
            )
            return cur.rowcount

    # --- Diagnostics & Stats ---
    def record_diagnostic(
        self,
        *,
        student_id: str,
        job_id: str,
        record_id: str,
        distance_km: float,
        duration_sec: int,
        step_minute: int,
        geometry_deviation_pct: float,
        initial_status: str,
    ) -> None:
        now = time.time()
        with self.connect() as conn:
            self._prune_diagnostics_locked(conn, now)
            conn.execute(
                """
                INSERT INTO diagnostics (
                    student_id, job_id, record_id, distance_km, duration_sec,
                    step_minute, geometry_deviation_pct, initial_status, latest_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_id,
                    job_id,
                    record_id,
                    distance_km,
                    duration_sec,
                    step_minute,
                    geometry_deviation_pct,
                    initial_status,
                    initial_status,
                    now,
                ),
            )

    def get_site_stats(self) -> dict[str, Any]:
        now = time.time()
        placeholders = ",".join("?" for _ in ACTIVE_TIMING_STATES)
        with self.connect() as conn:
            running = conn.execute(
                f"SELECT COUNT(*) AS c FROM jobs WHERE state IN ({placeholders})",
                ACTIVE_TIMING_STATES,
            ).fetchone()["c"]
            submitted_jobs = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE record_id IS NOT NULL"
            ).fetchone()["c"]
            meta_rows = conn.execute(
                "SELECT key, value FROM site_meta WHERE key IN ('tracking_since', 'legacy_submitted_base')"
            ).fetchall()
            meta = {r["key"]: r["value"] for r in meta_rows}
            tracking_since = float(meta.get("tracking_since") or now)
            legacy_base = int(meta.get("legacy_submitted_base") or 0)
            return {
                "running_count": int(running),
                "submitted_count": int(legacy_base + submitted_jobs),
                "tracking_since": tracking_since,
                "updated_at": now,
            }
