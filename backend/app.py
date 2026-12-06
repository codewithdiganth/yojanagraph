"""
YojanaGraph Backend Server (Flask REST API + Static SPA + Review & Application Pack).

Run locally:
    python backend/app.py
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import secrets
from typing import Any

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)

try:
    from backend.config import Config, get_pan_encryption_key, is_demo_mode
    from backend.demo_fetch import (
        DEFAULT_DEMO_IDENTITIES_PATH,
        DEMO_FETCH_DISABLED_MSG,
        DEMO_RECORD_NOT_FOUND_MSG,
        SIMULATED_FETCH_BANNER,
        lookup_demo_identity_and_discard,
    )
    from backend.doc_predictor import (
        DOC_LABELS,
        HAS_RAPIDFUZZ,
        get_demo_presets,
        parse_uploaded_document_in_memory,
        predict_document_mismatches,
    )
    from backend.engine import evaluate_eligibility, load_schemes
    from backend.field_checker import build_portal_required_fields_checklist
    from backend.id_documents import (
        DEMO_OTP_BANNER,
        ID_CONSENT_LINE,
        NORMAL_MODE_OTP_MESSAGE,
        check_id_card_name_mismatch,
        encrypt_pan,
        generate_demo_otp_code,
        get_scheme_id_requirements,
        hash_otp,
        mask_pan,
        validate_aadhaar_and_extract_last4,
        validate_pan_format,
    )
    from backend.models import (
        DEFAULT_DB_PATH,
        authenticate_citizen,
        confirm_and_prepare_application,
        confirm_uploaded_document,
        create_application,
        create_citizen,
        create_demo_fetch_otp,
        create_demo_otp_challenge,
        create_uploaded_document,
        get_application_by_id,
        get_citizen_by_id,
        get_citizen_document_by_id,
        get_id_document_record,
        get_scheme_by_id,
        get_uploaded_document_by_id,
        init_db,
        list_activity_logs,
        list_applications_for_citizen,
        list_citizen_documents,
        list_uploaded_documents_for_citizen,
        log_activity,
        mark_uploaded_document_deleted,
        save_id_document_record,
        simulate_demo_submission,
        update_application,
        upsert_citizen_document,
        verify_demo_fetch_otp,
        verify_demo_otp_attempt,
    )
    from backend.ocr_extractor import discard_sensitive_numbers, extract_document_via_ocr
    from backend.office_guidance import enrich_discrepancies_with_office_guidance
    from backend.pdf_generator import generate_application_pdf_bytes
    from backend.security import (
        SensitiveDataError,
        is_safe_local_redirect,
        sanitize_documents_for_storage,
        sanitize_profile_for_storage,
    )
    from backend.upload_security import (
        MAX_UPLOAD_BYTES,
        UploadValidationError,
        delete_upload_file,
        resolve_safe_upload_path,
        save_secure_upload,
    )
except ImportError:  # Allow running directly as `python backend/app.py`
    from config import Config, get_pan_encryption_key, is_demo_mode  # type: ignore
    from demo_fetch import (  # type: ignore
        DEFAULT_DEMO_IDENTITIES_PATH,
        DEMO_FETCH_DISABLED_MSG,
        DEMO_RECORD_NOT_FOUND_MSG,
        SIMULATED_FETCH_BANNER,
        lookup_demo_identity_and_discard,
    )
    from doc_predictor import (  # type: ignore
        DOC_LABELS,
        HAS_RAPIDFUZZ,
        get_demo_presets,
        parse_uploaded_document_in_memory,
        predict_document_mismatches,
    )
    from engine import evaluate_eligibility, load_schemes  # type: ignore
    from field_checker import build_portal_required_fields_checklist  # type: ignore
    from id_documents import (  # type: ignore
        DEMO_OTP_BANNER,
        ID_CONSENT_LINE,
        NORMAL_MODE_OTP_MESSAGE,
        check_id_card_name_mismatch,
        encrypt_pan,
        generate_demo_otp_code,
        get_scheme_id_requirements,
        hash_otp,
        mask_pan,
        validate_aadhaar_and_extract_last4,
        validate_pan_format,
    )
    from models import (  # type: ignore
        DEFAULT_DB_PATH,
        authenticate_citizen,
        confirm_and_prepare_application,
        confirm_uploaded_document,
        create_application,
        create_citizen,
        create_demo_fetch_otp,
        create_demo_otp_challenge,
        create_uploaded_document,
        get_application_by_id,
        get_citizen_by_id,
        get_citizen_document_by_id,
        get_id_document_record,
        get_scheme_by_id,
        get_uploaded_document_by_id,
        init_db,
        list_activity_logs,
        list_applications_for_citizen,
        list_citizen_documents,
        list_uploaded_documents_for_citizen,
        log_activity,
        mark_uploaded_document_deleted,
        save_id_document_record,
        simulate_demo_submission,
        update_application,
        upsert_citizen_document,
        verify_demo_fetch_otp,
        verify_demo_otp_attempt,
    )
    from ocr_extractor import discard_sensitive_numbers, extract_document_via_ocr  # type: ignore
    from office_guidance import enrich_discrepancies_with_office_guidance  # type: ignore
    from pdf_generator import generate_application_pdf_bytes  # type: ignore
    from security import (  # type: ignore
        SensitiveDataError,
        is_safe_local_redirect,
        sanitize_documents_for_storage,
        sanitize_profile_for_storage,
    )
    from upload_security import (  # type: ignore
        MAX_UPLOAD_BYTES,
        UploadValidationError,
        delete_upload_file,
        resolve_safe_upload_path,
        save_secure_upload,
    )


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
UPLOAD_DIR = BASE_DIR / "uploads"

load_dotenv(BASE_DIR / ".env")

app = Flask(
    __name__,
    static_folder=str(STATIC_DIR),
    static_url_path="",
    template_folder=str(TEMPLATE_DIR),
)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 64 * 1024  # 5 MB file + multipart overhead
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE_PATH"] = os.getenv("YOJANAGRAPH_DB_PATH") or str(DEFAULT_DB_PATH)
app.config["UPLOAD_DIR"] = os.getenv("YOJANAGRAPH_UPLOAD_DIR") or str(UPLOAD_DIR)
app.config["DEMO_IDENTITIES_PATH"] = os.getenv("YOJANAGRAPH_DEMO_IDENTITIES_PATH") or str(DEFAULT_DEMO_IDENTITIES_PATH)
app.config["DEMO_MODE"] = Config.DEMO_MODE
app.config["PAN_ENCRYPTION_KEY"] = Config.PAN_ENCRYPTION_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

_INITIALIZED_DB_PATHS: set[str] = set()


def _db_path() -> str:
    return str(app.config.get("DATABASE_PATH") or DEFAULT_DB_PATH)


def _upload_dir() -> Path:
    return Path(app.config.get("UPLOAD_DIR") or UPLOAD_DIR)


@app.errorhandler(413)
def _handle_payload_too_large(_err: Any) -> Any:
    return jsonify({"error": "File exceeds the 5 MB upload limit."}), 413


def _ensure_db_initialized() -> None:
    path = _db_path()
    if path not in _INITIALIZED_DB_PATHS or not Path(path).exists():
        init_db(path)
        _INITIALIZED_DB_PATHS.add(path)


@app.before_request
def _before_request_init_db() -> None:
    _ensure_db_initialized()


def _current_citizen() -> dict[str, Any] | None:
    cid = session.get("citizen_id")
    if not cid:
        return None
    citizen = get_citizen_by_id(int(cid), db_path=_db_path())
    if citizen is None:
        session.pop("citizen_id", None)
    return citizen


def _wants_json_response() -> bool:
    return request.path.startswith("/api/") or request.is_json or (
        request.accept_mimetypes.best == "application/json"
    )


def _require_citizen_or_response() -> tuple[dict[str, Any] | None, Any]:
    citizen = _current_citizen()
    if citizen is not None:
        return citizen, None
    if _wants_json_response():
        return None, (jsonify({"error": "Authentication required"}), 401)
    next_url = request.full_path.rstrip("?") if request.query_string else request.path
    return None, redirect(url_for("login_page", next=next_url))


def _load_owned_application(application_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None, Any]:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return None, None, err_resp
    app_rec = get_application_by_id(application_id, db_path=_db_path())
    if app_rec is None:
        if _wants_json_response():
            return citizen, None, (jsonify({"error": "Application not found"}), 404)
        abort(404)
    if app_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
        if _wants_json_response():
            return citizen, None, (jsonify({"error": "Forbidden: you do not own this application"}), 403)
        return citizen, None, (
            render_template(
                "error.html",
                title="Access Denied (403)",
                message="You do not have permission to view or modify another citizen's application.",
                citizen=citizen,
            ),
            403,
        )
    return citizen, app_rec, None


def _filter_documents_for_scheme(
    documents: list[dict[str, Any]],
    scheme: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Use ONLY document types listed in the scheme's verified required_docs."""
    req_docs = [str(d).strip().lower() for d in ((scheme or {}).get("required_docs") or []) if str(d).strip()]
    if not req_docs:
        return []
    allowed = set(req_docs)
    return [d for d in documents if str(d.get("doc_type", "")).strip().lower() in allowed]


def _evaluate_application_checks(
    field_values: dict[str, Any],
    documents: list[dict[str, Any]],
    scheme_id: str,
) -> dict[str, Any]:
    """Run document mismatch & readiness checks against the profile and selected scheme."""
    _, all_schemes = load_schemes()
    catalog_scheme = next((s for s in all_schemes if s["id"] == scheme_id), None)
    db_scheme = get_scheme_by_id(scheme_id, db_path=_db_path())
    required_docs: list[str] = []
    target_schemes: list[dict[str, Any]] = []

    if db_scheme is not None:
        required_docs = list(db_scheme.get("required_docs", []))
        target_schemes = [catalog_scheme or db_scheme]
    elif catalog_scheme:
        required_docs = list(catalog_scheme.get("required_docs", []))
        target_schemes = [catalog_scheme]

    filtered_docs = _filter_documents_for_scheme(documents, {"required_docs": required_docs})
    prediction = predict_document_mismatches(
        profile=field_values,
        documents=filtered_docs,
        required_docs=required_docs,
        target_schemes=target_schemes,
    )
    prediction["discrepancies"] = enrich_discrepancies_with_office_guidance(
        prediction.get("discrepancies", [])
    )
    return prediction


def _build_review_context(
    citizen: dict[str, Any],
    app_rec: dict[str, Any],
    error_message: str = "",
    demo_otp_code: str = "",
    id_message: str = "",
) -> dict[str, Any]:
    scheme = get_scheme_by_id(app_rec["scheme_id"], db_path=_db_path()) or {
        "id": app_rec["scheme_id"],
        "name": app_rec["scheme_id"],
        "portal": "",
        "official_url": "",
        "application_instructions": [],
        "status": "Pending Verification",
        "annual_benefit_inr": 0,
        "required_docs": [],
    }
    checks = dict(app_rec.get("check_results") or {})
    discrepancies = enrich_discrepancies_with_office_guidance(checks.get("discrepancies") or [])
    checks["discrepancies"] = discrepancies
    has_problems = len(discrepancies) > 0 or not bool(checks.get("all_verified", False))

    fv = app_rec.get("field_values") or {}
    docs = _filter_documents_for_scheme(app_rec.get("documents") or [], scheme)
    docs_by_type = {str(d.get("doc_type", "")).lower(): d for d in docs}
    required_docs = scheme.get("required_docs") or []

    checklist_items = []
    for dk in list(dict.fromkeys(required_docs)):
        d = docs_by_type.get(dk)
        checklist_items.append({
            "doc_type": dk,
            "label": DOC_LABELS.get(dk, {}).get("en", dk.replace("_", " ").title()),
            "required": True,
            "present": d is not None,
            "document": d,
        })

    official_url = str(scheme.get("official_url") or "").strip()
    scheme_status = str(scheme.get("status") or "").strip()
    can_open_portal = bool(official_url) and scheme_status.lower() != "pending verification"

    logs = list_activity_logs(citizen["id"], application_id=app_rec["id"], db_path=_db_path())
    portal_requirements = build_portal_required_fields_checklist(scheme, fv, docs, checks)
    id_requirements = get_scheme_id_requirements(scheme)
    id_record = get_id_document_record(app_rec["id"], db_path=_db_path())

    if portal_requirements.get("verified"):
        copy_fields = list(portal_requirements["pack_fields"])
    else:
        copy_fields = [
            {"label": "Full Name", "value": str(fv.get("full_name", ""))},
            {"label": "Father's / Guardian's Name", "value": str(fv.get("father_name", ""))},
            {"label": "Age", "value": str(fv.get("age", ""))},
            {"label": "Annual Income (INR)", "value": str(fv.get("annual_income", ""))},
            {"label": "Gender", "value": str(fv.get("gender", ""))},
            {"label": "Primary Role", "value": str(fv.get("role", ""))},
            {"label": "Area Type", "value": str(fv.get("area_type", ""))},
            {"label": "Selected Scheme", "value": str(scheme.get("name", ""))},
        ]
        for d in docs:
            dlabel = DOC_LABELS.get(str(d.get("doc_type", "")), {}).get("en", str(d.get("doc_type", "Document")))
            if d.get("name"):
                copy_fields.append({"label": f"{dlabel} — Name", "value": str(d["name"])})
            if d.get("dob"):
                copy_fields.append({"label": f"{dlabel} — DOB", "value": str(d["dob"])})
            if d.get("issue_date"):
                copy_fields.append({"label": f"{dlabel} — Issue Date", "value": str(d["issue_date"])})
            if d.get("valid_until"):
                copy_fields.append({"label": f"{dlabel} — Valid Until", "value": str(d["valid_until"])})

    return {
        "citizen": citizen,
        "application": app_rec,
        "scheme": scheme,
        "field_values": fv,
        "documents": docs,
        "check_results": checks,
        "discrepancies": discrepancies,
        "has_problems": has_problems,
        "checklist_items": checklist_items,
        "portal_requirements": portal_requirements,
        "id_requirements": id_requirements,
        "id_record": id_record,
        "demo_otp_code": demo_otp_code,
        "demo_otp_banner": DEMO_OTP_BANNER,
        "normal_mode_otp_message": NORMAL_MODE_OTP_MESSAGE,
        "id_message": id_message,
        "can_open_portal": can_open_portal,
        "copy_fields": copy_fields,
        "activity_logs": logs,
        "doc_labels": DOC_LABELS,
        "error_message": error_message,
        "return_to": f"/review/{app_rec['id']}",
        "demo_mode": is_demo_mode(app.config),
    }


def _has_application_problems(check_results: dict[str, Any] | None) -> bool:
    checks = check_results or {}
    discrepancies = checks.get("discrepancies") or []
    return len(discrepancies) > 0 or not bool(checks.get("all_verified", False))


# ---------------- Existing Core Routes ----------------


@app.get("/")
def index() -> Any:
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/api/health")
def health() -> Any:
    metadata, schemes = load_schemes()
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    return jsonify({
        "status": "ok",
        "app": "YojanaGraph",
        "schemes_loaded": len(schemes),
        "version": metadata.get("version", "1.0.0"),
        "extraction_mode": "gemini_with_fallback" if has_gemini else "deterministic_fallback",
        "fuzzy_engine": "rapidfuzz" if HAS_RAPIDFUZZ else "difflib_fallback",
        "privacy": "Zero raw document storage; in-memory processing only.",
    })


@app.get("/api/schemes")
def get_schemes() -> Any:
    metadata, schemes = load_schemes()
    return jsonify({"metadata": metadata, "schemes": schemes})


@app.get("/api/demo-presets")
def demo_presets() -> Any:
    return jsonify(get_demo_presets())


@app.post("/api/evaluate")
def api_evaluate() -> Any:
    payload = request.get_json(silent=True) or {}
    profile = payload.get("profile", payload)
    try:
        normalized = {
            "full_name": str(profile.get("full_name", "Citizen")).strip() or "Citizen",
            "father_name": str(profile.get("father_name", "")).strip(),
            "age": int(profile.get("age", 25)),
            "annual_income": float(profile.get("annual_income", 120000)),
            "gender": str(profile.get("gender", "All")).strip() or "All",
            "role": str(profile.get("role", "household")).strip() or "household",
            "area_type": str(profile.get("area_type", "Urban")).strip() or "Urban",
        }
    except (TypeError, ValueError) as exc:
        return jsonify({"error": f"Invalid profile input: {exc}"}), 400

    result = evaluate_eligibility(normalized)
    return jsonify(result)


@app.post("/api/parse-document")
def api_parse_document() -> Any:
    """Parse an uploaded document strictly in memory."""
    doc_type_hint = ""
    if "file" in request.files:
        uploaded = request.files["file"]
        content_bytes = uploaded.read()
        filename = uploaded.filename or "document.txt"
        mime_type = uploaded.mimetype or "text/plain"
        doc_type_hint = str(request.form.get("doc_type", "")).strip()
    else:
        payload = request.get_json(silent=True) or {}
        raw_text = str(payload.get("content", ""))
        filename = str(payload.get("filename", "pasted_document.txt"))
        mime_type = str(payload.get("mime_type", "text/plain"))
        doc_type_hint = str(payload.get("doc_type", "")).strip()
        content_bytes = raw_text.encode("utf-8")

    extracted = parse_uploaded_document_in_memory(
        filename=filename,
        content_bytes=content_bytes,
        mime_type=mime_type,
        doc_type_hint=doc_type_hint,
    )
    return jsonify(extracted)


@app.post("/api/predict-mismatch")
def api_predict_mismatch() -> Any:
    payload = request.get_json(silent=True) or {}
    profile = payload.get("profile", {})
    documents = payload.get("documents", [])

    eval_result = evaluate_eligibility(profile) if profile else None
    required_docs = payload.get("required_docs")
    target_schemes = payload.get("target_schemes")

    if eval_result:
        if required_docs is None:
            required_docs = eval_result["required_docs_union"]
        if target_schemes is None:
            target_schemes = [
                s for s in eval_result["eligible_schemes"] if s.get("recommended")
            ]

    prediction = predict_document_mismatches(
        profile=profile,
        documents=documents,
        required_docs=required_docs or [],
        target_schemes=target_schemes or [],
    )
    return jsonify(prediction)


@app.post("/api/sync-queue")
def api_sync_queue() -> Any:
    """
    Sync offline volunteer-queued citizen checks when connectivity returns.
    Re-verifies eligibility & readiness score without storing raw documents.
    """
    payload = request.get_json(silent=True) or {}
    items = payload.get("items", [])
    if not isinstance(items, list):
        return jsonify({"error": "items must be a list"}), 400

    synced_results = []
    for item in items:
        profile = item.get("profile", {})
        documents = item.get("documents", [])
        eval_res = evaluate_eligibility(profile)
        optimal_schemes = [s for s in eval_res["eligible_schemes"] if s.get("recommended")]
        doc_res = predict_document_mismatches(
            profile=profile,
            documents=documents,
            required_docs=eval_res["required_docs_union"],
            target_schemes=optimal_schemes,
        )
        synced_results.append({
            "local_id": item.get("local_id"),
            "citizen_name": profile.get("full_name", "Citizen"),
            "eligible_count": eval_res["eligible_count"],
            "optimal_count": eval_res["optimal_count"],
            "total_annual_benefit_inr": eval_res["total_annual_benefit_inr"],
            "readiness_score": doc_res["readiness_score"],
            "risk_level": doc_res["risk_level"],
            "synced_status": "verified",
        })

    return jsonify({
        "synced_count": len(synced_results),
        "results": synced_results,
        "privacy_notice": "Synced summary metrics only; zero raw document images persisted.",
    })


# ---------------- Authentication & Consent Routes ----------------


@app.route("/login", methods=["GET", "POST"])
def login_page() -> Any:
    next_url = request.args.get("next") or request.form.get("next") or "/"
    safe_next = next_url if is_safe_local_redirect(next_url) else "/"
    if request.method == "GET":
        return render_template("login.html", next_url=safe_next, error="")

    username = str(request.form.get("username", "")).strip()
    password = str(request.form.get("password", ""))
    citizen = authenticate_citizen(username, password, db_path=_db_path())
    if citizen is None:
        return render_template(
            "login.html",
            next_url=safe_next,
            error="Invalid username or password.",
        ), 401
    session["citizen_id"] = citizen["id"]
    return redirect(safe_next)


@app.route("/register", methods=["GET", "POST"])
def register_page() -> Any:
    next_url = request.args.get("next") or request.form.get("next") or "/"
    safe_next = next_url if is_safe_local_redirect(next_url) else "/"
    if request.method == "GET":
        return render_template("register.html", next_url=safe_next, error="")

    username = str(request.form.get("username", "")).strip()
    password = str(request.form.get("password", ""))
    data_consent = request.form.get("data_consent") in ("on", "true", "1", "yes")
    profile = {
        "full_name": request.form.get("full_name", "Citizen"),
        "father_name": request.form.get("father_name", ""),
        "age": request.form.get("age", 20),
        "annual_income": request.form.get("annual_income", 120000),
        "gender": request.form.get("gender", "Male"),
        "role": request.form.get("role", "student"),
        "area_type": request.form.get("area_type", "Rural"),
    }
    try:
        citizen = create_citizen(
            username=username,
            password=password,
            profile=profile,
            data_consent=data_consent,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        return render_template(
            "register.html",
            next_url=safe_next,
            error=str(exc),
        ), 400

    session["citizen_id"] = citizen["id"]
    return redirect(safe_next)


@app.route("/logout", methods=["GET", "POST"])
def logout_page() -> Any:
    session.pop("citizen_id", None)
    return redirect("/")


@app.post("/api/auth/register")
def api_auth_register() -> Any:
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    data_consent = bool(payload.get("data_consent"))
    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {
        "full_name": payload.get("full_name", "Citizen"),
        "father_name": payload.get("father_name", ""),
        "age": payload.get("age", 20),
        "annual_income": payload.get("annual_income", 120000),
        "gender": payload.get("gender", "Male"),
        "role": payload.get("role", "student"),
        "area_type": payload.get("area_type", "Rural"),
    }
    try:
        citizen = create_citizen(
            username=username,
            password=password,
            profile=profile,
            data_consent=data_consent,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        return jsonify({"error": str(exc)}), 400

    session["citizen_id"] = citizen["id"]
    return jsonify({"authenticated": True, "citizen": citizen}), 201


@app.post("/api/auth/login")
def api_auth_login() -> Any:
    payload = request.get_json(silent=True) or {}
    citizen = authenticate_citizen(
        username=str(payload.get("username", "")),
        password=str(payload.get("password", "")),
        db_path=_db_path(),
    )
    if citizen is None:
        return jsonify({"error": "Invalid username or password."}), 401
    session["citizen_id"] = citizen["id"]
    return jsonify({"authenticated": True, "citizen": citizen})


@app.post("/api/auth/logout")
def api_auth_logout() -> Any:
    session.pop("citizen_id", None)
    return jsonify({"authenticated": False})


@app.get("/api/auth/me")
def api_auth_me() -> Any:
    citizen = _current_citizen()
    if citizen is None:
        return jsonify({"authenticated": False, "citizen": None})
    return jsonify({"authenticated": True, "citizen": citizen})


# ---------------- Application Lifecycle API Routes ----------------


@app.get("/api/applications")
def api_list_applications() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp
    apps = list_applications_for_citizen(citizen["id"], db_path=_db_path())  # type: ignore[index]
    return jsonify({"applications": apps})


@app.post("/api/applications")
def api_create_application() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    payload = request.get_json(silent=True) or {}
    scheme_id = str(payload.get("scheme_id", "")).strip()
    if not scheme_id:
        return jsonify({"error": "scheme_id is required."}), 400

    raw_profile = payload.get("field_values") or payload.get("profile") or {}
    scheme = get_scheme_by_id(scheme_id, db_path=_db_path())
    if scheme is None:
        return jsonify({"error": f"Unknown scheme_id: {scheme_id}"}), 400

    saved_vault_docs = list_citizen_documents(citizen["id"], db_path=_db_path())  # type: ignore[index]
    if "documents" in payload and not payload.get("reuse_saved_documents"):
        raw_docs = payload.get("documents") or []
    else:
        raw_docs = [item["data"] for item in saved_vault_docs]

    requested_status = str(payload.get("status", "Ready for Review")).strip() or "Ready for Review"
    if requested_status not in ("Draft", "Ready for Review"):
        return jsonify({"error": "Initial status must be 'Draft' or 'Ready for Review'."}), 400

    try:
        clean_profile = sanitize_profile_for_storage(raw_profile)
        clean_docs = sanitize_documents_for_storage(raw_docs)
        scheme_docs = _filter_documents_for_scheme(clean_docs, scheme)
        check_results = _evaluate_application_checks(clean_profile, scheme_docs, scheme_id)
        created = create_application(
            citizen_id=citizen["id"],  # type: ignore[index]
            scheme_id=scheme_id,
            field_values=clean_profile,
            documents=scheme_docs,
            check_results=check_results,
            status=requested_status,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        return jsonify({"error": str(exc)}), 400

    # Reuse saved PAN/Aadhaar from citizen vault ONLY if the scheme requires them
    id_reqs = get_scheme_id_requirements(scheme)
    vault_by_type = {item["doc_type"]: item["data"] for item in saved_vault_docs}
    aadhaar_v = vault_by_type.get("aadhaar") if id_reqs["needs_aadhaar"] else None
    pan_v = vault_by_type.get("pan") if id_reqs["needs_pan"] else None
    if (aadhaar_v and aadhaar_v.get("masked_id")) or (pan_v and pan_v.get("encrypted_pan")):
        save_id_document_record(
            application_id=created["id"],
            citizen_id=citizen["id"],  # type: ignore[index]
            aadhaar_masked=str(aadhaar_v.get("masked_id", "")) if aadhaar_v else "",
            aadhaar_last4=str(aadhaar_v.get("masked_id", ""))[-4:] if (aadhaar_v and aadhaar_v.get("masked_id")) else "",
            aadhaar_name=str(aadhaar_v.get("name", "")) if aadhaar_v else "",
            aadhaar_format_passed=bool(aadhaar_v and aadhaar_v.get("masked_id")),
            pan_encrypted=str(pan_v.get("encrypted_pan", "")) if pan_v else "",
            pan_masked=str(pan_v.get("masked_id", "")) if pan_v else "",
            pan_name=str(pan_v.get("name", "")) if pan_v else "",
            pan_format_passed=bool(pan_v and pan_v.get("encrypted_pan")),
            db_path=_db_path(),
        )

    has_problems = _has_application_problems(created.get("check_results"))
    next_url = f"/review/{created['id']}" if has_problems else f"/proceed/{created['id']}"
    return jsonify({
        "application": created,
        "has_problems": has_problems,
        "next_url": next_url,
        "proceed_url": f"/proceed/{created['id']}",
        "review_url": f"/review/{created['id']}",
    }), 201


@app.get("/api/applications/<int:application_id>")
def api_get_application(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp
    scheme = get_scheme_by_id(app_rec["scheme_id"], db_path=_db_path())  # type: ignore[index]
    logs = list_activity_logs(citizen["id"], application_id=application_id, db_path=_db_path())  # type: ignore[index]
    portal_reqs = build_portal_required_fields_checklist(
        scheme or {},
        app_rec.get("field_values") or {},  # type: ignore[union-attr]
        app_rec.get("documents") or [],  # type: ignore[union-attr]
        app_rec.get("check_results") or {},  # type: ignore[union-attr]
    )
    return jsonify({
        "application": app_rec,
        "scheme": scheme,
        "activity_logs": logs,
        "portal_requirements": portal_reqs,
    })


@app.put("/api/applications/<int:application_id>")
def api_update_application(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    payload = request.get_json(silent=True) or {}
    new_scheme_id = str(payload.get("scheme_id") or app_rec["scheme_id"]).strip()  # type: ignore[index]
    raw_profile = payload.get("field_values") or payload.get("profile")
    raw_docs = payload.get("documents")

    try:
        clean_profile = (
            sanitize_profile_for_storage(raw_profile)
            if raw_profile is not None
            else app_rec["field_values"]  # type: ignore[index]
        )
        clean_docs = (
            sanitize_documents_for_storage(raw_docs)
            if raw_docs is not None
            else app_rec["documents"]  # type: ignore[index]
        )
        check_results = _evaluate_application_checks(clean_profile, clean_docs, new_scheme_id)
        requested_status = str(payload.get("status", "Ready for Review")).strip() or "Ready for Review"
        if requested_status not in ("Draft", "Ready for Review"):
            requested_status = "Ready for Review"
        updated = update_application(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            scheme_id=new_scheme_id,
            field_values=clean_profile,
            documents=clean_docs,
            check_results=check_results,
            status=requested_status,
            continue_anyway=False,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        return jsonify({"error": str(exc)}), 400

    has_problems = _has_application_problems(updated.get("check_results"))
    next_url = f"/review/{updated['id']}" if has_problems else f"/proceed/{updated['id']}"
    return jsonify({
        "application": updated,
        "has_problems": has_problems,
        "next_url": next_url,
        "proceed_url": f"/proceed/{updated['id']}",
        "review_url": f"/review/{updated['id']}",
    })


# ---------------- Review, Edit-and-Return, Confirm & PDF Routes ----------------


@app.get("/review/<int:application_id>")
def review_application_page(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp
    ctx = _build_review_context(citizen, app_rec)  # type: ignore[arg-type]
    return render_template("review.html", **ctx)


@app.route("/applications/<int:application_id>/edit", methods=["GET", "POST"])
def edit_application_step(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    step = request.args.get("step") or request.form.get("step") or "personal"
    field = request.args.get("field") or request.form.get("field") or ""
    raw_return_to = request.args.get("return_to") or request.form.get("return_to") or f"/review/{application_id}"
    return_to = raw_return_to if is_safe_local_redirect(raw_return_to) else f"/review/{application_id}"

    if request.method == "GET":
        _, all_schemes = load_schemes()
        return render_template(
            "edit_application.html",
            citizen=citizen,
            application=app_rec,
            step=step,
            field=field,
            return_to=return_to,
            schemes=all_schemes,
            doc_labels=DOC_LABELS,
            error="",
        )

    # POST: apply edits to profile, scheme, or documents, re-run checks, and return to review
    fv = dict(app_rec["field_values"])  # type: ignore[index]
    docs = list(app_rec["documents"])  # type: ignore[index]
    scheme_id = str(app_rec["scheme_id"])  # type: ignore[index]

    if "full_name" in request.form:
        fv["full_name"] = request.form.get("full_name", fv.get("full_name", ""))
    if "father_name" in request.form:
        fv["father_name"] = request.form.get("father_name", fv.get("father_name", ""))
    if "age" in request.form:
        fv["age"] = request.form.get("age", fv.get("age", 20))
    if "annual_income" in request.form:
        fv["annual_income"] = request.form.get("annual_income", fv.get("annual_income", 0))
    if "gender" in request.form:
        fv["gender"] = request.form.get("gender", fv.get("gender", "Male"))
    if "role" in request.form:
        fv["role"] = request.form.get("role", fv.get("role", "student"))
    if "area_type" in request.form:
        fv["area_type"] = request.form.get("area_type", fv.get("area_type", "Rural"))
    if "scheme_id" in request.form and request.form.get("scheme_id"):
        scheme_id = str(request.form.get("scheme_id")).strip()

    if "documents_json" in request.form:
        try:
            docs = json.loads(request.form.get("documents_json") or "[]")
        except json.JSONDecodeError:
            _, all_schemes = load_schemes()
            return render_template(
                "edit_application.html",
                citizen=citizen,
                application=app_rec,
                step=step,
                field=field,
                return_to=return_to,
                schemes=all_schemes,
                doc_labels=DOC_LABELS,
                error="Invalid documents JSON format.",
            ), 400
    else:
        # Update indexed document fields if submitted via HTML form
        doc_count = request.form.get("doc_count")
        if doc_count is not None:
            updated_docs = []
            for idx in range(int(doc_count)):
                if request.form.get(f"doc_{idx}_remove") == "1":
                    continue
                inc_raw = str(request.form.get(f"doc_{idx}_annual_income", "")).strip()
                updated_docs.append({
                    "doc_type": request.form.get(f"doc_{idx}_doc_type", "aadhaar"),
                    "filename": request.form.get(f"doc_{idx}_filename", ""),
                    "name": request.form.get(f"doc_{idx}_name", ""),
                    "father_name": request.form.get(f"doc_{idx}_father_name", ""),
                    "dob": request.form.get(f"doc_{idx}_dob", ""),
                    "annual_income": float(inc_raw) if inc_raw else None,
                    "issue_date": request.form.get(f"doc_{idx}_issue_date", ""),
                    "valid_until": request.form.get(f"doc_{idx}_valid_until", ""),
                    "extraction_mode": request.form.get(f"doc_{idx}_extraction_mode", "edited"),
                })
            docs = updated_docs

    try:
        clean_profile = sanitize_profile_for_storage(fv)
        clean_docs = sanitize_documents_for_storage(docs)
        check_results = _evaluate_application_checks(clean_profile, clean_docs, scheme_id)
        update_application(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            scheme_id=scheme_id,
            field_values=clean_profile,
            documents=clean_docs,
            check_results=check_results,
            status="Ready for Review",
            continue_anyway=False,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        _, all_schemes = load_schemes()
        return render_template(
            "edit_application.html",
            citizen=citizen,
            application=app_rec,
            step=step,
            field=field,
            return_to=return_to,
            schemes=all_schemes,
            doc_labels=DOC_LABELS,
            error=str(exc),
        ), 400

    return redirect(return_to)


@app.post("/review/<int:application_id>/confirm")
def confirm_review_application(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    if request.is_json:
        payload = request.get_json(silent=True) or {}
        confirm_accurate = bool(payload.get("confirm_accurate"))
        continue_anyway = bool(payload.get("continue_anyway"))
    else:
        confirm_accurate = request.form.get("confirm_accurate") in ("on", "true", "1", "yes")
        continue_anyway = request.form.get("continue_anyway") in ("on", "true", "1", "yes")

    try:
        updated = confirm_and_prepare_application(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            confirm_accurate=confirm_accurate,
            continue_anyway=continue_anyway,
            db_path=_db_path(),
        )
    except ValueError as exc:
        if _wants_json_response():
            return jsonify({"error": str(exc)}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 400

    if _wants_json_response():
        logs = list_activity_logs(citizen["id"], application_id=application_id, db_path=_db_path())  # type: ignore[index]
        return jsonify({"application": updated, "activity_logs": logs})
    return redirect(url_for("review_application_page", application_id=application_id))


@app.post("/api/applications/<int:application_id>/confirm")
def api_confirm_application(application_id: int) -> Any:
    citizen, _, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp
    payload = request.get_json(silent=True) or {}
    confirm_accurate = bool(payload.get("confirm_accurate"))
    continue_anyway = bool(payload.get("continue_anyway"))
    try:
        updated = confirm_and_prepare_application(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            confirm_accurate=confirm_accurate,
            continue_anyway=continue_anyway,
            db_path=_db_path(),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    logs = list_activity_logs(citizen["id"], application_id=application_id, db_path=_db_path())  # type: ignore[index]
    return jsonify({"application": updated, "activity_logs": logs})


@app.route("/proceed/<int:application_id>", methods=["GET", "POST"])
def proceed_application_page(application_id: int) -> Any:
    """
    Single final Proceed page shown directly when all document checks pass.
    If any document problem exists and application isn't prepared yet, redirect
    to /review/<application_id> to enforce the fix/continue-anyway gate.
    """
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    ctx = _build_review_context(citizen, app_rec)  # type: ignore[arg-type]
    is_ready_pack = app_rec["status"] in ("Prepared for Submission", "Demo Submitted (Simulated)")  # type: ignore[index]

    if request.method == "GET":
        if ctx["has_problems"] and not is_ready_pack:
            return redirect(url_for("review_application_page", application_id=application_id))
        return render_template("proceed.html", **ctx)

    # POST: Proceed -> set status to Confirmed by Student then Prepared for Submission
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        confirm_accurate = bool(payload.get("confirm_accurate"))
    else:
        confirm_accurate = request.form.get("confirm_accurate") in ("on", "true", "1", "yes")

    if ctx["has_problems"] and not is_ready_pack:
        if _wants_json_response():
            return jsonify({"error": "Fix these before applying"}), 400
        return redirect(url_for("review_application_page", application_id=application_id))

    try:
        updated = confirm_and_prepare_application(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            confirm_accurate=confirm_accurate,
            continue_anyway=False,
            db_path=_db_path(),
        )
    except ValueError as exc:
        if _wants_json_response():
            return jsonify({"error": str(exc)}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
        return render_template("proceed.html", **ctx), 400

    if _wants_json_response():
        logs = list_activity_logs(citizen["id"], application_id=application_id, db_path=_db_path())  # type: ignore[index]
        return jsonify({"application": updated, "activity_logs": logs})
    return redirect(url_for("proceed_application_page", application_id=application_id))


@app.post("/proceed/<int:application_id>/simulate")
@app.post("/api/applications/<int:application_id>/simulate")
def simulate_application_submission(application_id: int) -> Any:
    """DEMO MODE ONLY: simulate submission without contacting any government portal."""
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    if not is_demo_mode(app.config):
        if _wants_json_response():
            return jsonify({"error": "Demo mode is disabled."}), 403
        return (
            render_template(
                "error.html",
                title="Demo Mode Disabled (403)",
                message="Simulated submission is only available when DEMO_MODE=true.",
                citizen=citizen,
            ),
            403,
        )

    try:
        updated = simulate_demo_submission(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            db_path=_db_path(),
        )
    except ValueError as exc:
        if _wants_json_response():
            return jsonify({"error": str(exc)}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
        return render_template("proceed.html", **ctx), 400

    if _wants_json_response():
        logs = list_activity_logs(citizen["id"], application_id=application_id, db_path=_db_path())  # type: ignore[index]
        return jsonify({"application": updated, "activity_logs": logs})
    return redirect(url_for("proceed_application_page", application_id=application_id))


@app.get("/review/<int:application_id>/pdf")
@app.get("/proceed/<int:application_id>/pdf")
@app.get("/api/applications/<int:application_id>/pdf")
def download_application_pdf(application_id: int) -> Any:
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp
    scheme = get_scheme_by_id(app_rec["scheme_id"], db_path=_db_path()) or {  # type: ignore[index]
        "id": app_rec["scheme_id"],  # type: ignore[index]
        "name": app_rec["scheme_id"],  # type: ignore[index]
        "portal": "",
        "official_url": "",
        "status": "Pending Verification",
        "required_docs": [],
    }
    id_record = get_id_document_record(application_id, db_path=_db_path())
    pdf_bytes = generate_application_pdf_bytes(
        app_rec,  # type: ignore[arg-type]
        scheme,
        demo_mode=is_demo_mode(app.config),
        id_record=id_record,
    )
    log_activity(
        citizen_id=citizen["id"],  # type: ignore[index]
        action="PDF_GENERATED",
        application_id=application_id,
        status_to=app_rec["status"],  # type: ignore[index]
        details={"bytes": len(pdf_bytes)},
        db_path=_db_path(),
    )
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"yojanagraph_application_{application_id}.pdf",
    )


# ---------------- Scheme-Specific ID Collection (PAN / Aadhaar) & DEMO OTP ----------------


@app.post("/applications/<int:application_id>/id-documents")
@app.post("/api/applications/<int:application_id>/id-documents")
def submit_id_documents(application_id: int) -> Any:
    """
    Collect and format-check PAN and/or Aadhaar ONLY when required by the selected scheme.
    - Never stores full Aadhaar (discards after Verhoeff check, keeps only last 4 digits).
    - Encrypts PAN with Fernet (key from .env/config) and displays masked (ABCDE****F).
    - Checks typed PAN/Aadhaar card name against profile name with office guidance.
    - Generates a salted-hash 6-digit DEMO OTP when DEMO_MODE=true.
    """
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    scheme = get_scheme_by_id(app_rec["scheme_id"], db_path=_db_path())  # type: ignore[index]
    id_reqs = get_scheme_id_requirements(scheme)
    if not id_reqs["verified"]:
        if _wants_json_response():
            return jsonify({"error": id_reqs["message"]}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=id_reqs["message"])  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 400

    if not id_reqs["needs_pan"] and not id_reqs["needs_aadhaar"]:
        msg = "Selected scheme does not require PAN or Aadhaar."
        if _wants_json_response():
            return jsonify({"error": msg}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=msg)  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 400

    data = request.get_json(silent=True) or {} if request.is_json else request.form
    profile_name = str((app_rec.get("field_values") or {}).get("full_name", "")).strip()  # type: ignore[union-attr]

    aadhaar_masked = ""
    aadhaar_last4 = ""
    aadhaar_name = ""
    aadhaar_passed = False

    pan_encrypted = ""
    pan_masked = ""
    pan_name = ""
    pan_passed = False

    new_discrepancies: list[dict[str, Any]] = []
    submitted_any = False

    if id_reqs["needs_aadhaar"]:
        raw_aadhaar = str(data.get("aadhaar_number", "")).strip()
        aadhaar_name = str(data.get("aadhaar_name", "")).strip()
        if raw_aadhaar:
            submitted_any = True
            try:
                aadhaar_masked, aadhaar_last4 = validate_aadhaar_and_extract_last4(raw_aadhaar)
                aadhaar_passed = True
            except ValueError as exc:
                if _wants_json_response():
                    return jsonify({"error": str(exc)}), 400
                ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
                return render_template("review.html", **ctx), 400
            finally:
                raw_aadhaar = ""
            log_activity(
                citizen_id=citizen["id"],  # type: ignore[index]
                action="ID_FORMAT_CHECK_PASSED",
                application_id=application_id,
                details={"doc_type": "aadhaar", "status": "Format check passed"},
                db_path=_db_path(),
            )
            mismatch = check_id_card_name_mismatch(profile_name, aadhaar_name, "aadhaar")
            if mismatch:
                new_discrepancies.append(mismatch)

    if id_reqs["needs_pan"]:
        raw_pan = str(data.get("pan_number", "")).strip()
        pan_name = str(data.get("pan_name", "")).strip()
        if raw_pan:
            submitted_any = True
            try:
                norm_pan = validate_pan_format(raw_pan)
                fernet_key = get_pan_encryption_key(app.config)
                pan_encrypted = encrypt_pan(norm_pan, fernet_key)
                pan_masked = mask_pan(norm_pan)
                pan_passed = True
            except (ValueError, RuntimeError) as exc:
                if _wants_json_response():
                    return jsonify({"error": str(exc)}), 400
                ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
                return render_template("review.html", **ctx), 400
            finally:
                raw_pan = ""
            log_activity(
                citizen_id=citizen["id"],  # type: ignore[index]
                action="ID_FORMAT_CHECK_PASSED",
                application_id=application_id,
                details={"doc_type": "pan", "status": "Format check passed"},
                db_path=_db_path(),
            )
            mismatch = check_id_card_name_mismatch(profile_name, pan_name, "pan")
            if mismatch:
                new_discrepancies.append(mismatch)

    if not submitted_any:
        msg = "Please enter the required ID details."
        if _wants_json_response():
            return jsonify({"error": msg}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=msg)  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 400

    id_record = save_id_document_record(
        application_id=application_id,
        citizen_id=citizen["id"],  # type: ignore[index]
        aadhaar_masked=aadhaar_masked,
        aadhaar_last4=aadhaar_last4,
        aadhaar_name=aadhaar_name,
        aadhaar_format_passed=aadhaar_passed,
        pan_encrypted=pan_encrypted,
        pan_masked=pan_masked,
        pan_name=pan_name,
        pan_format_passed=pan_passed,
        db_path=_db_path(),
    )

    # Update application.documents with sanitized PAN/Aadhaar metadata and re-run checks
    merged_docs = list(app_rec.get("documents") or [])  # type: ignore[union-attr]
    if aadhaar_passed:
        merged_docs = [d for d in merged_docs if str(d.get("doc_type", "")).lower() != "aadhaar"]
        merged_docs.append({
            "doc_type": "aadhaar",
            "name": aadhaar_name or profile_name,
            "masked_id": aadhaar_masked,
            "extraction_mode": "format_check",
        })
    if pan_passed:
        merged_docs = [d for d in merged_docs if str(d.get("doc_type", "")).lower() != "pan"]
        merged_docs.append({
            "doc_type": "pan",
            "name": pan_name or profile_name,
            "masked_id": pan_masked,
            "encrypted_pan": pan_encrypted,
            "extraction_mode": "format_check",
        })

    checks = _evaluate_application_checks(
        app_rec.get("field_values") or {},  # type: ignore[union-attr]
        merged_docs,
        app_rec["scheme_id"],  # type: ignore[index]
    )
    existing_disc = [
        d for d in (checks.get("discrepancies") or [])
        if d.get("code") not in ("AADHAAR_NAME_MISMATCH", "PAN_NAME_MISMATCH")
    ]
    merged_disc = [*existing_disc, *new_discrepancies]
    checks["discrepancies"] = enrich_discrepancies_with_office_guidance(merged_disc)
    checks["discrepancy_count"] = len(checks["discrepancies"])
    if new_discrepancies:
        checks["all_verified"] = False
        for nm in new_discrepancies:
            log_activity(
                citizen_id=citizen["id"],  # type: ignore[index]
                action="ID_NAME_MISMATCH_DETECTED",
                application_id=application_id,
                details={"doc_type": nm["docs_involved"][0], "severity": nm["severity"]},
                db_path=_db_path(),
            )
    updated_app = update_application(
        application_id=application_id,
        citizen_id=citizen["id"],  # type: ignore[index]
        documents=merged_docs,
        check_results=checks,
        status=app_rec["status"] if app_rec["status"] in ("Draft", "Ready for Review") else "Ready for Review",  # type: ignore[index]
        db_path=_db_path(),
    )

    # DEMO OTP generation if DEMO_MODE=true
    demo_otp_code = ""
    otp_challenge = None
    if is_demo_mode(app.config):
        demo_otp_code = generate_demo_otp_code()
        salt, digest = hash_otp(demo_otp_code)
        otp_challenge = create_demo_otp_challenge(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            otp_salt=salt,
            otp_hash=digest,
            db_path=_db_path(),
        )

    safe_record = {k: v for k, v in id_record.items() if k != "pan_encrypted"}
    if _wants_json_response():
        resp_body: dict[str, Any] = {
            "id_record": safe_record,
            "status_label": "Format check passed",
            "discrepancies": new_discrepancies,
            "application": updated_app,
            "demo_mode": is_demo_mode(app.config),
        }
        if is_demo_mode(app.config):
            resp_body["demo_otp"] = demo_otp_code
            resp_body["demo_otp_banner"] = DEMO_OTP_BANNER
            resp_body["otp_challenge"] = otp_challenge
        else:
            resp_body["otp_message"] = NORMAL_MODE_OTP_MESSAGE
        return jsonify(resp_body)

    ctx = _build_review_context(
        citizen,  # type: ignore[arg-type]
        updated_app,
        demo_otp_code=demo_otp_code,
        id_message="Format check passed",
    )
    return render_template("review.html", **ctx)


@app.post("/applications/<int:application_id>/demo-otp")
@app.post("/api/applications/<int:application_id>/demo-otp")
def verify_demo_otp(application_id: int) -> Any:
    """DEMO MODE ONLY: verify simulated 6-digit OTP against salted hash (5-min expiry, 3 attempts)."""
    citizen, app_rec, err_resp = _load_owned_application(application_id)
    if err_resp is not None:
        return err_resp

    if not is_demo_mode(app.config):
        if _wants_json_response():
            return jsonify({"error": NORMAL_MODE_OTP_MESSAGE}), 403
        ctx = _build_review_context(citizen, app_rec, error_message=NORMAL_MODE_OTP_MESSAGE)  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 403

    data = request.get_json(silent=True) or {} if request.is_json else request.form
    entered_otp = str(data.get("otp", "")).strip()

    try:
        result = verify_demo_otp_attempt(
            application_id=application_id,
            citizen_id=citizen["id"],  # type: ignore[index]
            entered_otp=entered_otp,
            db_path=_db_path(),
        )
    except (ValueError, LookupError) as exc:
        if _wants_json_response():
            return jsonify({"error": str(exc)}), 400
        ctx = _build_review_context(citizen, app_rec, error_message=str(exc))  # type: ignore[arg-type]
        return render_template("review.html", **ctx), 400

    if _wants_json_response():
        return jsonify({
            "demo_otp_completed": result["completed"],
            "banner": DEMO_OTP_BANNER,
        })
    ctx = _build_review_context(
        citizen,  # type: ignore[arg-type]
        app_rec,  # type: ignore[arg-type]
        id_message="DEMO OTP completed (simulated; no real verification happens).",
    )
    return render_template("review.html", **ctx)


# ---------------- Secure Document Upload + OCR Extraction Routes ----------------


@app.post("/api/uploads/extract")
def api_upload_and_extract() -> Any:
    """
    Securely upload PNG/JPG/JPEG/PDF (<=5 MB, validated by real bytes),
    run pytesseract (eng+kan) + pdf2image OCR, discard Aadhaar/bank/OTP numbers,
    and delete the file immediately unless keep_file=true.
    """
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    if "file" not in request.files:
        return jsonify({"error": "No file part provided."}), 400
    uploaded = request.files["file"]
    content_bytes = uploaded.read()
    filename = uploaded.filename or ""
    keep_file = str(request.form.get("keep_file", "false")).strip().lower() in ("1", "true", "on", "yes")

    app_id_raw = str(request.form.get("application_id", "")).strip()
    application_id: int | None = None
    if app_id_raw:
        try:
            application_id = int(app_id_raw)
        except ValueError:
            return jsonify({"error": "Invalid application_id."}), 400
        app_rec = get_application_by_id(application_id, db_path=_db_path())
        if app_rec is None:
            return jsonify({"error": "Application not found."}), 404
        if app_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
            return jsonify({"error": "Forbidden: you do not own this application."}), 403

    upload_dir = _upload_dir()
    try:
        stored = save_secure_upload(filename, content_bytes, upload_dir)
    except UploadValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    stored_path = Path(stored["stored_path"])  # type: ignore[arg-type]
    stored_filename = str(stored["stored_filename"])
    file_deleted = False
    try:
        extraction = extract_document_via_ocr(
            file_path=stored_path,
            mime_type=str(stored["detected_mime"]),
            original_filename=str(stored["original_filename"]),
        )
    except Exception as exc:
        delete_upload_file(upload_dir, stored_filename)
        return jsonify({"error": f"OCR extraction failed: {exc}"}), 422
    finally:
        if not keep_file:
            file_deleted = delete_upload_file(upload_dir, stored_filename)

    upload_rec = create_uploaded_document(
        citizen_id=citizen["id"],  # type: ignore[index]
        original_filename=str(stored["original_filename"]),
        stored_filename=stored_filename,
        detected_mime=str(stored["detected_mime"]),
        file_size_bytes=int(stored["file_size_bytes"]),  # type: ignore[arg-type]
        keep_file=keep_file,
        file_deleted=file_deleted,
        extracted_fields=extraction,
        application_id=application_id,
        db_path=_db_path(),
    )

    log_activity(
        citizen_id=citizen["id"],  # type: ignore[index]
        action="DOCUMENT_OCR_EXTRACTED",
        application_id=application_id,
        details={
            "upload_id": upload_rec["id"],
            "mime": stored["detected_mime"],
            "keep_file": keep_file,
            "file_deleted": file_deleted,
            "aadhaar_discarded": extraction.get("aadhaar_discarded", False),
        },
        db_path=_db_path(),
    )

    safe_upload = {k: v for k, v in upload_rec.items() if k != "stored_filename"}
    return jsonify({
        "upload": safe_upload,
        "extraction": extraction,
    }), 201


@app.post("/api/uploads/<int:upload_id>/confirm")
def api_confirm_upload_fields(upload_id: int) -> Any:
    """
    Student confirms/corrects OCR-extracted fields ('Please check and correct')
    before values are used for checks or portal data pack.
    """
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    upload_rec = get_uploaded_document_by_id(upload_id, db_path=_db_path())
    if upload_rec is None:
        return jsonify({"error": "Upload not found."}), 404
    if upload_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
        return jsonify({"error": "Forbidden: you do not own this upload."}), 403

    payload = request.get_json(silent=True) or {}
    if not payload.get("confirmed", True):
        return jsonify({"error": "Student confirmation is required before using extracted fields."}), 400

    # Strip any Aadhaar/bank/OTP numbers if student pasted one while editing
    raw_fields = payload.get("fields") or payload
    cleaned_map: dict[str, str] = {}
    aadhaar_discarded = False
    for key in (
        "name",
        "father_name",
        "dob",
        "income_amount",
        "issue_date",
        "expiry_date",
        "certificate_type",
        "category",
    ):
        val = str(raw_fields.get(key, "") or "").strip()
        cleaned_val, found_aadhaar = discard_sensitive_numbers(val)
        if found_aadhaar:
            aadhaar_discarded = True
        cleaned_map[key] = cleaned_val.strip()

    income_digits = "".join(ch for ch in cleaned_map["income_amount"] if ch.isdigit())
    doc_entry = {
        "doc_type": (cleaned_map["certificate_type"] or "unknown").lower().replace(" ", "_"),
        "filename": upload_rec["original_filename"],
        "name": cleaned_map["name"],
        "father_name": cleaned_map["father_name"],
        "dob": cleaned_map["dob"],
        "annual_income": int(income_digits) if income_digits else None,
        "issue_date": cleaned_map["issue_date"],
        "valid_until": cleaned_map["expiry_date"],
        "category": cleaned_map["category"],
        "extraction_mode": "pytesseract_ocr_confirmed",
        "ocr_confidences": (upload_rec.get("extracted_fields") or {}).get("fields", {}),
        "confirmed": True,
    }

    try:
        clean_docs = sanitize_documents_for_storage([doc_entry])
    except SensitiveDataError as exc:
        return jsonify({"error": str(exc)}), 400

    confirmed_rec = confirm_uploaded_document(
        upload_id=upload_id,
        citizen_id=citizen["id"],  # type: ignore[index]
        confirmed_fields=clean_docs[0],
        db_path=_db_path(),
    )

    # Optionally delete kept file if student unchecks keep_file on confirm
    if "keep_file" in payload and not bool(payload.get("keep_file")):
        if delete_upload_file(_upload_dir(), upload_rec["stored_filename"]):
            confirmed_rec = mark_uploaded_document_deleted(
                upload_id=upload_id,
                citizen_id=citizen["id"],  # type: ignore[index]
                db_path=_db_path(),
            )

    updated_app = None
    app_id = payload.get("application_id") or upload_rec.get("application_id")
    if app_id:
        app_rec = get_application_by_id(int(app_id), db_path=_db_path())
        if app_rec is None:
            return jsonify({"error": "Application not found."}), 404
        if app_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
            return jsonify({"error": "Forbidden: you do not own this application."}), 403

        existing_docs = [
            d for d in (app_rec.get("documents") or [])
            if not (d.get("doc_type") == clean_docs[0]["doc_type"] and d.get("filename") == clean_docs[0]["filename"])
        ]
        merged_docs = [*existing_docs, clean_docs[0]]
        checks = _evaluate_application_checks(app_rec["field_values"], merged_docs, app_rec["scheme_id"])
        updated_app = update_application(
            application_id=int(app_id),
            citizen_id=citizen["id"],  # type: ignore[index]
            documents=merged_docs,
            check_results=checks,
            status="Ready for Review",
            db_path=_db_path(),
        )

    log_activity(
        citizen_id=citizen["id"],  # type: ignore[index]
        action="DOCUMENT_FIELDS_CONFIRMED",
        application_id=int(app_id) if app_id else None,
        details={"upload_id": upload_id, "aadhaar_discarded": aadhaar_discarded},
        db_path=_db_path(),
    )

    safe_upload = {k: v for k, v in confirmed_rec.items() if k != "stored_filename"}
    return jsonify({
        "upload": safe_upload,
        "confirmed_document": clean_docs[0],
        "aadhaar_discarded": aadhaar_discarded,
        "application": updated_app,
    })


@app.get("/uploads/<int:upload_id>")
@app.get("/api/uploads/<int:upload_id>")
def get_owned_upload_file(upload_id: int) -> Any:
    """Owner-only access to a kept uploaded file (never public)."""
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    upload_rec = get_uploaded_document_by_id(upload_id, db_path=_db_path())
    if upload_rec is None:
        return jsonify({"error": "Upload not found."}), 404
    if upload_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
        if _wants_json_response():
            return jsonify({"error": "Forbidden: you do not own this upload."}), 403
        return (
            render_template(
                "error.html",
                title="Access Denied (403)",
                message="You do not have permission to access another citizen's uploaded document.",
                citizen=citizen,
            ),
            403,
        )

    if upload_rec["file_deleted"] or not upload_rec["keep_file"]:
        return jsonify({"error": "Uploaded file was deleted after extraction."}), 404

    target = resolve_safe_upload_path(_upload_dir(), upload_rec["stored_filename"])
    if target is None or not target.exists():
        return jsonify({"error": "Uploaded file not found on disk."}), 404

    resp = send_file(
        target,
        mimetype=upload_rec["detected_mime"],
        as_attachment=True,
        download_name=upload_rec["original_filename"],
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.delete("/api/uploads/<int:upload_id>")
def delete_owned_upload(upload_id: int) -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    upload_rec = get_uploaded_document_by_id(upload_id, db_path=_db_path())
    if upload_rec is None:
        return jsonify({"error": "Upload not found."}), 404
    if upload_rec["citizen_id"] != citizen["id"]:  # type: ignore[index]
        return jsonify({"error": "Forbidden: you do not own this upload."}), 403

    delete_upload_file(_upload_dir(), upload_rec["stored_filename"])
    updated = mark_uploaded_document_deleted(upload_id, citizen["id"], db_path=_db_path())  # type: ignore[index]
    safe_upload = {k: v for k, v in updated.items() if k != "stored_filename"}
    return jsonify({"deleted": True, "upload": safe_upload})


@app.get("/api/uploads")
def list_owned_uploads() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp
    items = list_uploaded_documents_for_citizen(citizen["id"], db_path=_db_path())  # type: ignore[index]
    safe_items = [{k: v for k, v in item.items() if k != "stored_filename"} for item in items]
    return jsonify({"uploads": safe_items})


# ---------------- Document Collection ("Your documents") & Simulated Demo Fetch ----------------


_COLLECTION_DOC_TYPES = frozenset({
    "pan",
    "income_certificate",
    "caste_certificate",
    "marks_card",
    "residence_certificate",
    "bank_passbook",
    "aadhaar",
})


def _safe_vault_item(item: dict[str, Any]) -> dict[str, Any]:
    data = dict(item.get("data") or {})
    data.pop("encrypted_pan", None)
    return {**item, "data": data}


@app.get("/documents")
def documents_collection_page() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp
    saved = [_safe_vault_item(x) for x in list_citizen_documents(citizen["id"], db_path=_db_path())]  # type: ignore[index]
    by_type = {x["doc_type"]: x["data"] for x in saved}
    return render_template(
        "documents.html",
        citizen=citizen,
        saved_docs=saved,
        docs_by_type=by_type,
        consent_line=ID_CONSENT_LINE,
        demo_mode=is_demo_mode(app.config),
        demo_fetch_disabled_msg=DEMO_FETCH_DISABLED_MSG,
        simulated_fetch_banner=SIMULATED_FETCH_BANNER,
    )


@app.get("/api/profile-documents")
def api_list_profile_documents() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp
    items = [_safe_vault_item(x) for x in list_citizen_documents(citizen["id"], db_path=_db_path())]  # type: ignore[index]
    return jsonify({"documents": items})


@app.get("/api/profile-documents/<int:doc_row_id>")
def api_get_profile_document(doc_row_id: int) -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp
    item = get_citizen_document_by_id(doc_row_id, db_path=_db_path())
    if item is None:
        return jsonify({"error": "Document not found."}), 404
    if item["citizen_id"] != citizen["id"]:  # type: ignore[index]
        return jsonify({"error": "Forbidden: you do not own this document."}), 403
    return jsonify({"document": _safe_vault_item(item)})


@app.post("/api/profile-documents")
def api_save_profile_document() -> Any:
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    payload = request.get_json(silent=True) or {}
    doc_type = str(payload.get("doc_type", "")).strip().lower()
    if doc_type not in _COLLECTION_DOC_TYPES:
        return jsonify({"error": f"Unsupported document type: {doc_type}"}), 400

    source_mode = str(payload.get("source_mode", "manual")).strip() or "manual"
    if source_mode not in ("manual", "ocr", "simulated_demo_fetch"):
        source_mode = "manual"

    doc_data: dict[str, Any] = {
        "doc_type": doc_type,
        "filename": str(payload.get("filename", "")).strip(),
        "name": str(payload.get("name", "")).strip(),
        "father_name": str(payload.get("father_name", "")).strip(),
        "dob": str(payload.get("dob", "")).strip(),
        "annual_income": payload.get("annual_income"),
        "issue_date": str(payload.get("issue_date", "")).strip(),
        "valid_until": str(payload.get("valid_until", "")).strip(),
        "category": str(payload.get("category", "")).strip(),
        "address": str(payload.get("address", "")).strip(),
        "ifsc": str(payload.get("ifsc", "")).strip(),
        "extraction_mode": source_mode,
    }

    if doc_type == "aadhaar":
        raw_aadhaar = str(payload.get("aadhaar_number", "")).strip()
        if raw_aadhaar:
            try:
                masked, _last4 = validate_aadhaar_and_extract_last4(raw_aadhaar)
                doc_data["masked_id"] = masked
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            finally:
                raw_aadhaar = ""
        elif payload.get("masked_id"):
            doc_data["masked_id"] = str(payload["masked_id"]).strip()

    if doc_type == "pan":
        raw_pan = str(payload.get("pan_number", "")).strip()
        if raw_pan:
            try:
                norm_pan = validate_pan_format(raw_pan)
                doc_data["encrypted_pan"] = encrypt_pan(norm_pan, get_pan_encryption_key(app.config))
                doc_data["masked_id"] = mask_pan(norm_pan)
            except (ValueError, RuntimeError) as exc:
                return jsonify({"error": str(exc)}), 400
            finally:
                raw_pan = ""

    if doc_type == "bank_passbook":
        if payload.get("bank_account_number") or payload.get("account_number"):
            return jsonify({"error": "Only the last 4 digits of bank account number may be stored."}), 400
        doc_data["bank_last4"] = str(payload.get("bank_last4", "")).strip()

    try:
        saved = upsert_citizen_document(
            citizen_id=citizen["id"],  # type: ignore[index]
            doc_type=doc_type,
            doc_data=doc_data,
            source_mode=source_mode,
            db_path=_db_path(),
        )
    except (ValueError, SensitiveDataError) as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"document": _safe_vault_item(saved)}), 201


@app.post("/api/demo-fetch/request-otp")
def api_demo_fetch_request_otp() -> Any:
    """
    DEMO_MODE=true ONLY: Simulated fetch (demo) against demo_identities.json.
    Discards full 12-digit number immediately and creates a salted-hash DEMO OTP.
    """
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    if not is_demo_mode(app.config):
        return jsonify({"error": DEMO_FETCH_DISABLED_MSG}), 403

    payload = request.get_json(silent=True) or {}
    raw_number = str(payload.get("aadhaar_number", "")).strip()
    try:
        matched, masked, _last4 = lookup_demo_identity_and_discard(
            raw_number,
            path=app.config.get("DEMO_IDENTITIES_PATH"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    finally:
        raw_number = ""

    if matched is None:
        return jsonify({"error": DEMO_RECORD_NOT_FOUND_MSG, "masked_aadhaar": masked}), 404

    demo_otp = generate_demo_otp_code()
    salt, digest = hash_otp(demo_otp)
    challenge = create_demo_fetch_otp(
        citizen_id=citizen["id"],  # type: ignore[index]
        masked_aadhaar=masked,
        payload=matched,
        otp_salt=salt,
        otp_hash=digest,
        db_path=_db_path(),
    )
    return jsonify({
        "label": "Simulated fetch (demo)",
        "banner": SIMULATED_FETCH_BANNER,
        "masked_aadhaar": masked,
        "demo_otp": demo_otp,
        "challenge": challenge,
    })


@app.post("/api/demo-fetch/verify-otp")
def api_demo_fetch_verify_otp() -> Any:
    """DEMO_MODE=true ONLY: verify DEMO OTP and return editable simulated demo fields."""
    citizen, err_resp = _require_citizen_or_response()
    if err_resp is not None:
        return err_resp

    if not is_demo_mode(app.config):
        return jsonify({"error": DEMO_FETCH_DISABLED_MSG}), 403

    payload = request.get_json(silent=True) or {}
    entered_otp = str(payload.get("otp", "")).strip()
    try:
        res = verify_demo_fetch_otp(
            citizen_id=citizen["id"],  # type: ignore[index]
            entered_otp=entered_otp,
            db_path=_db_path(),
        )
    except (ValueError, LookupError) as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "label": "Simulated fetch (demo)",
        "banner": SIMULATED_FETCH_BANNER,
        "completed": res["completed"],
        "masked_aadhaar": res["masked_aadhaar"],
        "identity": res["identity"],
    })


if __name__ == "__main__":
    _ensure_db_initialized()
    port = int(os.getenv("PORT", "5050"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=port, debug=debug)
