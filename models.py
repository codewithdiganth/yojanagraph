"""
SQLite Persistence & Domain Models for YojanaGraph.

Models:
- Citizen: registered user profile with salted password_hash and data consent record.
- Scheme: scheme metadata synced non-destructively from data/schemes.json (official_url,
  application_instructions, status).
- Application: citizen's prepared application linked to citizen + scheme, storing field values,
  document metadata (names & dates), check results, lifecycle status, and timestamps.
- ActivityLog: audit trail of review, confirmation, preparation, and PDF export events.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

try:
    from backend.engine import load_schemes
    from backend.security import (
        SensitiveDataError,
        hash_password,
        sanitize_documents_for_storage,
        sanitize_profile_for_storage,
        verify_password,
    )
except ImportError:
    from engine import load_schemes  # type: ignore
    from security import (  # type: ignore
        SensitiveDataError,
        hash_password,
        sanitize_documents_for_storage,
        sanitize_profile_for_storage,
        verify_password,
    )


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "yojanagraph.db"

VALID_APPLICATION_STATUSES: tuple[str, ...] = (
    "Draft",
    "Ready for Review",
    "Confirmed by Student",
    "Prepared for Submission",
    "Demo Submitted (Simulated)",
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else DEFAULT_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Initialize SQLite tables non-destructively and sync scheme catalog."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS citizens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                father_name TEXT DEFAULT '',
                age INTEGER DEFAULT 20,
                annual_income REAL DEFAULT 0,
                gender TEXT DEFAULT 'All',
                role TEXT DEFAULT 'student',
                area_type TEXT DEFAULT 'Rural',
                data_consent INTEGER NOT NULL DEFAULT 0,
                data_consent_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS schemes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_kn TEXT DEFAULT '',
                level TEXT DEFAULT '',
                category TEXT DEFAULT '',
                portal TEXT DEFAULT '',
                official_url TEXT DEFAULT '',
                application_instructions TEXT,
                status TEXT NOT NULL DEFAULT 'Verified',
                annual_benefit_inr INTEGER DEFAULT 0,
                required_docs_json TEXT DEFAULT '[]',
                required_fields TEXT DEFAULT '[]',
                benefit_summary TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS uploaded_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                citizen_id INTEGER NOT NULL REFERENCES citizens(id) ON DELETE CASCADE,
                application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                detected_mime TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                keep_file INTEGER NOT NULL DEFAULT 0,
                file_deleted INTEGER NOT NULL DEFAULT 1,
                extracted_fields_json TEXT NOT NULL,
                confirmed_fields_json TEXT DEFAULT '{}',
                confirmed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                citizen_id INTEGER NOT NULL REFERENCES citizens(id) ON DELETE CASCADE,
                scheme_id TEXT NOT NULL REFERENCES schemes(id),
                field_values_json TEXT NOT NULL,
                documents_json TEXT NOT NULL,
                check_results_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Draft',
                continue_anyway INTEGER NOT NULL DEFAULT 0,
                confirmed_at TEXT,
                prepared_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                citizen_id INTEGER NOT NULL REFERENCES citizens(id) ON DELETE CASCADE,
                application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
                action TEXT NOT NULL,
                status_from TEXT DEFAULT '',
                status_to TEXT DEFAULT '',
                details_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            """
        )
        # Non-destructive column migration for existing DBs
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(schemes)").fetchall()}
        if "required_fields" not in cols:
            conn.execute("ALTER TABLE schemes ADD COLUMN required_fields TEXT DEFAULT '[]'")
            conn.commit()
    sync_schemes_to_db(db_path)


def sync_schemes_to_db(db_path: Path | str | None = None) -> None:
    """
    Non-destructively seed schemes from data/schemes.json into the schemes table.
    Existing scheme rows (including any custom official_url, application_instructions,
    or status values) are preserved untouched.
    """
    _, schemes = load_schemes()
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        for s in schemes:
            sid = str(s["id"])
            existing = conn.execute("SELECT id FROM schemes WHERE id = ?", (sid,)).fetchone()
            if existing is not None:
                continue
            official_url = str(s.get("official_url") or s.get("apply_url") or "").strip()
            instructions = s.get("application_instructions")
            instructions_json = json.dumps(instructions) if instructions else None
            status = str(s.get("status") or ("Verified" if official_url else "Pending Verification"))
            req_fields = s.get("required_fields")
            req_fields_json = json.dumps(req_fields) if isinstance(req_fields, list) else "[]"
            conn.execute(
                """
                INSERT INTO schemes (
                    id, name, name_kn, level, category, portal,
                    official_url, application_instructions, status,
                    annual_benefit_inr, required_docs_json, required_fields, benefit_summary, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    str(s.get("name", sid)),
                    str(s.get("name_kn", "")),
                    str(s.get("level", "")),
                    str(s.get("category", "")),
                    str(s.get("portal", "")),
                    official_url,
                    instructions_json,
                    status,
                    int(s.get("annual_benefit_inr", 0)),
                    json.dumps(s.get("required_docs", [])),
                    req_fields_json,
                    str(s.get("benefit_summary", "")),
                    now,
                ),
            )
        conn.commit()


# ---------------- Citizen Repository ----------------


def _row_to_citizen(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "username": row["username"],
        "full_name": row["full_name"],
        "father_name": row["father_name"],
        "age": row["age"],
        "annual_income": row["annual_income"],
        "gender": row["gender"],
        "role": row["role"],
        "area_type": row["area_type"],
        "data_consent": bool(row["data_consent"]),
        "data_consent_at": row["data_consent_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_citizen(
    username: str,
    password: str,
    profile: dict[str, Any],
    data_consent: bool,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Create a new citizen account with salted password hash and recorded data consent."""
    uname = username.strip().lower()
    if not uname:
        raise ValueError("Username is required.")
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters.")
    if not data_consent:
        raise ValueError("Data consent is required at profile creation.")

    # Validate profile without triggering forbidden-key errors on auth password itself
    clean_profile = sanitize_profile_for_storage(profile)
    now = utc_now_iso()
    pw_hash = hash_password(password)

    with get_connection(db_path) as conn:
        existing = conn.execute("SELECT id FROM citizens WHERE username = ?", (uname,)).fetchone()
        if existing is not None:
            raise ValueError("An account with this username already exists.")
        cur = conn.execute(
            """
            INSERT INTO citizens (
                username, password_hash, full_name, father_name,
                age, annual_income, gender, role, area_type,
                data_consent, data_consent_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uname,
                pw_hash,
                clean_profile["full_name"],
                clean_profile["father_name"],
                clean_profile["age"],
                clean_profile["annual_income"],
                clean_profile["gender"],
                clean_profile["role"],
                clean_profile["area_type"],
                1,
                now,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM citizens WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_citizen(row)  # type: ignore[return-value]


def authenticate_citizen(
    username: str,
    password: str,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Authenticate citizen credentials against stored salted password_hash."""
    uname = (username or "").strip().lower()
    if not uname or not password:
        return None
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM citizens WHERE username = ?", (uname,)).fetchone()
    if row is None or not verify_password(row["password_hash"], password):
        return None
    return _row_to_citizen(row)


def get_citizen_by_id(citizen_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM citizens WHERE id = ?", (int(citizen_id),)).fetchone()
    return _row_to_citizen(row)


# ---------------- Scheme Repository ----------------


def _parse_instructions(raw: str | None) -> list[str]:
    if not raw:
        return []
    stripped = raw.strip()
    if not stripped:
        return []
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
        if isinstance(parsed, str) and parsed.strip():
            return [line.strip() for line in parsed.splitlines() if line.strip()]
    except json.JSONDecodeError:
        return [line.strip() for line in stripped.splitlines() if line.strip()]
    return []


def get_scheme_by_id(scheme_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM schemes WHERE id = ?", (scheme_id,)).fetchone()
    if row is None:
        return None
    instructions = _parse_instructions(row["application_instructions"])
    return {
        "id": row["id"],
        "name": row["name"],
        "name_kn": row["name_kn"],
        "level": row["level"],
        "category": row["category"],
        "portal": row["portal"],
        "official_url": row["official_url"] or "",
        "application_instructions": instructions,
        "status": row["status"],
        "annual_benefit_inr": int(row["annual_benefit_inr"] or 0),
        "required_docs": json.loads(row["required_docs_json"] or "[]"),
        "required_fields": json.loads(row["required_fields"] or "[]"),
        "benefit_summary": row["benefit_summary"] or "",
        "updated_at": row["updated_at"],
    }


def update_scheme_portal_info(
    scheme_id: str,
    official_url: str | None = None,
    application_instructions: list[str] | str | None = None,
    status: str | None = None,
    required_fields: list[str] | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Update official_url, application_instructions, status, or required_fields in the schemes table."""
    existing = get_scheme_by_id(scheme_id, db_path)
    if existing is None:
        return None
    new_url = existing["official_url"] if official_url is None else official_url.strip()
    if application_instructions is None:
        new_instr_raw = json.dumps(existing["application_instructions"]) if existing["application_instructions"] else None
    elif isinstance(application_instructions, list):
        new_instr_raw = json.dumps(application_instructions) if application_instructions else None
    else:
        lines = [ln.strip() for ln in str(application_instructions).splitlines() if ln.strip()]
        new_instr_raw = json.dumps(lines) if lines else None
    new_status = existing["status"] if status is None else status.strip()
    new_req_fields = existing["required_fields"] if required_fields is None else [
        str(f).strip() for f in required_fields if str(f).strip()
    ]

    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE schemes
            SET official_url = ?, application_instructions = ?, status = ?, required_fields = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_url, new_instr_raw, new_status, json.dumps(new_req_fields), utc_now_iso(), scheme_id),
        )
        conn.commit()
    return get_scheme_by_id(scheme_id, db_path)


# ---------------- Application & ActivityLog Repository ----------------


def _row_to_application(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "citizen_id": int(row["citizen_id"]),
        "scheme_id": row["scheme_id"],
        "field_values": json.loads(row["field_values_json"] or "{}"),
        "documents": json.loads(row["documents_json"] or "[]"),
        "check_results": json.loads(row["check_results_json"] or "{}"),
        "status": row["status"],
        "continue_anyway": bool(row["continue_anyway"]),
        "confirmed_at": row["confirmed_at"],
        "prepared_at": row["prepared_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def log_activity(
    citizen_id: int,
    action: str,
    application_id: int | None = None,
    status_from: str = "",
    status_to: str = "",
    details: dict[str, Any] | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    now = utc_now_iso()
    details_json = json.dumps(details or {})
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO activity_logs (
                citizen_id, application_id, action, status_from, status_to, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (int(citizen_id), application_id, action, status_from, status_to, details_json, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM activity_logs WHERE id = ?", (cur.lastrowid,)).fetchone()
    return {
        "id": int(row["id"]),
        "citizen_id": int(row["citizen_id"]),
        "application_id": row["application_id"],
        "action": row["action"],
        "status_from": row["status_from"],
        "status_to": row["status_to"],
        "details": json.loads(row["details_json"] or "{}"),
        "created_at": row["created_at"],
    }


def list_activity_logs(
    citizen_id: int,
    application_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        if application_id is not None:
            rows = conn.execute(
                "SELECT * FROM activity_logs WHERE citizen_id = ? AND application_id = ? ORDER BY id ASC",
                (int(citizen_id), int(application_id)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM activity_logs WHERE citizen_id = ? ORDER BY id DESC",
                (int(citizen_id),),
            ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "citizen_id": int(r["citizen_id"]),
            "application_id": r["application_id"],
            "action": r["action"],
            "status_from": r["status_from"],
            "status_to": r["status_to"],
            "details": json.loads(r["details_json"] or "{}"),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def create_application(
    citizen_id: int,
    scheme_id: str,
    field_values: dict[str, Any],
    documents: list[dict[str, Any]],
    check_results: dict[str, Any],
    status: str = "Ready for Review",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    if status not in ("Draft", "Ready for Review"):
        raise ValueError(f"Invalid initial application status: {status}")
    scheme = get_scheme_by_id(scheme_id, db_path)
    if scheme is None:
        raise ValueError(f"Unknown scheme_id: {scheme_id}")

    clean_fields = sanitize_profile_for_storage(field_values)
    clean_docs = sanitize_documents_for_storage(documents)
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO applications (
                citizen_id, scheme_id, field_values_json, documents_json,
                check_results_json, status, continue_anyway, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                int(citizen_id),
                scheme_id,
                json.dumps(clean_fields),
                json.dumps(clean_docs),
                json.dumps(check_results),
                status,
                now,
                now,
            ),
        )
        conn.commit()
        app_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()

    log_activity(
        citizen_id=citizen_id,
        action="APPLICATION_CREATED",
        application_id=app_id,
        status_to=status,
        details={"scheme_id": scheme_id},
        db_path=db_path,
    )
    return _row_to_application(row)  # type: ignore[return-value]


def get_application_by_id(application_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (int(application_id),)).fetchone()
    return _row_to_application(row)


def list_applications_for_citizen(citizen_id: int, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM applications WHERE citizen_id = ? ORDER BY updated_at DESC, id DESC",
            (int(citizen_id),),
        ).fetchall()
    return [_row_to_application(r) for r in rows if r is not None]  # type: ignore[misc]


def update_application(
    application_id: int,
    citizen_id: int,
    scheme_id: str | None = None,
    field_values: dict[str, Any] | None = None,
    documents: list[dict[str, Any]] | None = None,
    check_results: dict[str, Any] | None = None,
    status: str | None = None,
    continue_anyway: bool | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    existing = get_application_by_id(application_id, db_path)
    if existing is None:
        raise LookupError("Application not found")
    if existing["citizen_id"] != int(citizen_id):
        raise PermissionError("Access denied: you do not own this application")

    new_scheme_id = scheme_id if scheme_id is not None else existing["scheme_id"]
    if get_scheme_by_id(new_scheme_id, db_path) is None:
        raise ValueError(f"Unknown scheme_id: {new_scheme_id}")

    new_fields = (
        sanitize_profile_for_storage(field_values)
        if field_values is not None
        else existing["field_values"]
    )
    new_docs = (
        sanitize_documents_for_storage(documents)
        if documents is not None
        else existing["documents"]
    )
    new_checks = check_results if check_results is not None else existing["check_results"]
    new_status = status if status is not None else "Ready for Review"
    if new_status not in VALID_APPLICATION_STATUSES:
        raise ValueError(f"Invalid application status: {new_status}")
    new_continue = existing["continue_anyway"] if continue_anyway is None else bool(continue_anyway)
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE applications
            SET scheme_id = ?, field_values_json = ?, documents_json = ?,
                check_results_json = ?, status = ?, continue_anyway = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_scheme_id,
                json.dumps(new_fields),
                json.dumps(new_docs),
                json.dumps(new_checks),
                new_status,
                1 if new_continue else 0,
                now,
                int(application_id),
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (int(application_id),)).fetchone()

    log_activity(
        citizen_id=citizen_id,
        action="APPLICATION_UPDATED",
        application_id=application_id,
        status_from=existing["status"],
        status_to=new_status,
        details={"scheme_id": new_scheme_id},
        db_path=db_path,
    )
    return _row_to_application(row)  # type: ignore[return-value]


def confirm_and_prepare_application(
    application_id: int,
    citizen_id: int,
    confirm_accurate: bool,
    continue_anyway: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Validate student confirmation and document readiness, then transition status:
    current -> 'Confirmed by Student' -> 'Prepared for Submission', logging both in ActivityLog.
    """
    existing = get_application_by_id(application_id, db_path)
    if existing is None:
        raise LookupError("Application not found")
    if existing["citizen_id"] != int(citizen_id):
        raise PermissionError("Access denied: you do not own this application")
    if not confirm_accurate:
        raise ValueError("You must tick 'I confirm that the information above is correct and belongs to me.'")

    check_results = existing["check_results"] or {}
    discrepancies = check_results.get("discrepancies") or []
    has_problems = len(discrepancies) > 0 or not bool(check_results.get("all_verified", False))
    if has_problems and not continue_anyway:
        raise ValueError("Fix these before applying or tick 'Continue anyway' to proceed.")

    prev_status = existing["status"]
    now_confirm = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE applications
            SET status = ?, continue_anyway = ?, confirmed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            ("Confirmed by Student", 1 if continue_anyway else 0, now_confirm, now_confirm, int(application_id)),
        )
        conn.commit()

    log_activity(
        citizen_id=citizen_id,
        action="CONFIRMED_BY_STUDENT",
        application_id=application_id,
        status_from=prev_status,
        status_to="Confirmed by Student",
        details={"continue_anyway": bool(continue_anyway)},
        db_path=db_path,
    )

    now_prepare = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE applications
            SET status = ?, prepared_at = ?, updated_at = ?
            WHERE id = ?
            """,
            ("Prepared for Submission", now_prepare, now_prepare, int(application_id)),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (int(application_id),)).fetchone()

    log_activity(
        citizen_id=citizen_id,
        action="PREPARED_FOR_SUBMISSION",
        application_id=application_id,
        status_from="Confirmed by Student",
        status_to="Prepared for Submission",
        details={"scheme_id": existing["scheme_id"]},
        db_path=db_path,
    )
    return _row_to_application(row)  # type: ignore[return-value]


def simulate_demo_submission(
    application_id: int,
    citizen_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    DEMO MODE ONLY: Transition a prepared application to 'Demo Submitted (Simulated)'
    and log the simulated event in ActivityLog. Never sends anything to any portal.
    """
    existing = get_application_by_id(application_id, db_path)
    if existing is None:
        raise LookupError("Application not found")
    if existing["citizen_id"] != int(citizen_id):
        raise PermissionError("Access denied: you do not own this application")
    if existing["status"] not in ("Prepared for Submission", "Demo Submitted (Simulated)"):
        raise ValueError("Application must be Prepared for Submission before simulating submission.")

    prev_status = existing["status"]
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE applications
            SET status = ?, updated_at = ?
            WHERE id = ?
            """,
            ("Demo Submitted (Simulated)", now, int(application_id)),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (int(application_id),)).fetchone()

    log_activity(
        citizen_id=citizen_id,
        action="DEMO_SUBMITTED_SIMULATED",
        application_id=application_id,
        status_from=prev_status,
        status_to="Demo Submitted (Simulated)",
        details={"simulated": True, "sent_to_portal": False},
        db_path=db_path,
    )
    return _row_to_application(row)  # type: ignore[return-value]


# ---------------- Uploaded Documents Repository ----------------


def _row_to_uploaded_doc(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "citizen_id": int(row["citizen_id"]),
        "application_id": row["application_id"],
        "original_filename": row["original_filename"],
        "stored_filename": row["stored_filename"],
        "detected_mime": row["detected_mime"],
        "file_size_bytes": int(row["file_size_bytes"]),
        "keep_file": bool(row["keep_file"]),
        "file_deleted": bool(row["file_deleted"]),
        "extracted_fields": json.loads(row["extracted_fields_json"] or "{}"),
        "confirmed_fields": json.loads(row["confirmed_fields_json"] or "{}"),
        "confirmed": bool(row["confirmed"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_uploaded_document(
    citizen_id: int,
    original_filename: str,
    stored_filename: str,
    detected_mime: str,
    file_size_bytes: int,
    keep_file: bool,
    file_deleted: bool,
    extracted_fields: dict[str, Any],
    application_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO uploaded_documents (
                citizen_id, application_id, original_filename, stored_filename,
                detected_mime, file_size_bytes, keep_file, file_deleted,
                extracted_fields_json, confirmed_fields_json, confirmed,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', 0, ?, ?)
            """,
            (
                int(citizen_id),
                application_id,
                original_filename,
                stored_filename,
                detected_mime,
                int(file_size_bytes),
                1 if keep_file else 0,
                1 if file_deleted else 0,
                json.dumps(extracted_fields),
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM uploaded_documents WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_uploaded_doc(row)  # type: ignore[return-value]


def get_uploaded_document_by_id(upload_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM uploaded_documents WHERE id = ?", (int(upload_id),)).fetchone()
    return _row_to_uploaded_doc(row)


def list_uploaded_documents_for_citizen(citizen_id: int, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM uploaded_documents WHERE citizen_id = ? ORDER BY id DESC",
            (int(citizen_id),),
        ).fetchall()
    return [_row_to_uploaded_doc(r) for r in rows if r is not None]  # type: ignore[misc]


def confirm_uploaded_document(
    upload_id: int,
    citizen_id: int,
    confirmed_fields: dict[str, Any],
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    existing = get_uploaded_document_by_id(upload_id, db_path)
    if existing is None:
        raise LookupError("Uploaded document not found")
    if existing["citizen_id"] != int(citizen_id):
        raise PermissionError("Access denied: you do not own this upload")

    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE uploaded_documents
            SET confirmed_fields_json = ?, confirmed = 1, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(confirmed_fields), now, int(upload_id)),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM uploaded_documents WHERE id = ?", (int(upload_id),)).fetchone()
    return _row_to_uploaded_doc(row)  # type: ignore[return-value]


def mark_uploaded_document_deleted(
    upload_id: int,
    citizen_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    existing = get_uploaded_document_by_id(upload_id, db_path)
    if existing is None:
        raise LookupError("Uploaded document not found")
    if existing["citizen_id"] != int(citizen_id):
        raise PermissionError("Access denied: you do not own this upload")

    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE uploaded_documents
            SET keep_file = 0, file_deleted = 1, updated_at = ?
            WHERE id = ?
            """,
            (now, int(upload_id)),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM uploaded_documents WHERE id = ?", (int(upload_id),)).fetchone()
    return _row_to_uploaded_doc(row)  # type: ignore[return-value]
