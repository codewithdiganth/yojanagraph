"""
YojanaGraph Backend Server (Flask REST API + Static SPA).

Run locally:
    python backend/app.py
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

try:
    from backend.doc_predictor import (
        HAS_RAPIDFUZZ,
        get_demo_presets,
        parse_uploaded_document_in_memory,
        predict_document_mismatches,
    )
    from backend.engine import evaluate_eligibility, load_schemes
except ImportError:  # Allow running directly as `python backend/app.py`
    from doc_predictor import (  # type: ignore
        HAS_RAPIDFUZZ,
        get_demo_presets,
        parse_uploaded_document_in_memory,
        predict_document_mismatches,
    )
    from engine import evaluate_eligibility, load_schemes  # type: ignore


BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

load_dotenv(BASE_DIR / ".env")

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB in-memory cap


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


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5050"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=port, debug=debug)
