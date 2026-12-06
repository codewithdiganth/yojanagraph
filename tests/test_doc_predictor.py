from datetime import date
import io
from pathlib import Path
import sys

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.doc_predictor import (  # noqa: E402
    fuzzy_name_similarity,
    get_demo_presets,
    parse_uploaded_document_in_memory,
    predict_document_mismatches,
)
from backend.engine import evaluate_eligibility  # noqa: E402


def test_fuzzy_name_similarity_behaviors():
    assert fuzzy_name_similarity("Ramesh Kumar", "Ramesh Kumar") == 100.0
    assert fuzzy_name_similarity("Sri Ramesh Kumar", "Ramesh Kumar") == 100.0
    partial = fuzzy_name_similarity("Ramesh Kumar", "Ramesh K")
    severe = fuzzy_name_similarity("Ramesh Kumar", "Suresh M")
    assert 70.0 <= partial < 98.0
    assert severe < 65.0


def test_clean_vs_mismatch_demo_presets():
    presets = get_demo_presets()
    clean = presets["clean"]
    eval_clean = evaluate_eligibility(clean["profile"])
    optimal_clean = [s for s in eval_clean["eligible_schemes"] if s.get("recommended")]
    res_clean = predict_document_mismatches(
        profile=clean["profile"],
        documents=clean["documents"],
        required_docs=eval_clean["required_docs_union"],
        target_schemes=optimal_clean,
    )
    assert res_clean["readiness_score"] == 100
    assert res_clean["risk_level"] == "READY"
    assert res_clean["all_verified"] is True
    assert res_clean["discrepancy_count"] == 0

    mismatch = presets["mismatch"]
    eval_mis = evaluate_eligibility(mismatch["profile"])
    optimal_mis = [s for s in eval_mis["eligible_schemes"] if s.get("recommended")]
    res_mis = predict_document_mismatches(
        profile=mismatch["profile"],
        documents=mismatch["documents"],
        required_docs=eval_mis["required_docs_union"],
        target_schemes=optimal_mis,
    )
    assert res_mis["readiness_score"] < 55
    assert res_mis["risk_level"] == "HIGH_REJECTION_RISK"
    assert res_mis["all_verified"] is False
    codes = {d["code"] for d in res_mis["discrepancies"]}
    assert "NAME_SEVERE_MISMATCH" in codes
    assert "NAME_SPELLING_VARIATION" in codes
    assert "FATHER_NAME_SEVERE_MISMATCH" in codes
    assert "FATHER_NAME_SPELLING_VARIATION" in codes
    assert "CERTIFICATE_EXPIRED" in codes
    assert "MISSING_REQUIRED_DOCS" in codes
    for d in res_mis["discrepancies"]:
        assert d.get("contact")
        assert d.get("helpline")


def test_in_memory_document_parser_never_writes_to_disk():
    sample_text = (
        b"Document Type: income_certificate\n"
        b"Name: Ramesh K\n"
        b"Father Name: Mahesh Gowda\n"
        b"Annual Income: Rs. 2,85,000\n"
        b"Valid Until: 2024-03-15\n"
    )
    before_files = set(YOJANAGRAPH_ROOT.rglob("*"))
    parsed = parse_uploaded_document_in_memory("mock_income_cert.txt", sample_text, "text/plain")
    after_files = set(YOJANAGRAPH_ROOT.rglob("*"))

    assert before_files == after_files
    assert parsed["stored_on_disk"] is False
    assert parsed["doc_type"] == "income_certificate"
    assert parsed["name"] == "Ramesh K"
    assert parsed["father_name"] == "Mahesh Gowda"
    assert parsed["annual_income"] == 285000
    assert parsed["valid_until"] == "2024-03-15"


def test_api_upload_and_sync_queue():
    client = app.test_client()
    upload_resp = client.post(
        "/api/parse-document",
        data={
            "file": (
                io.BytesIO(b"Name: Savitha Rao\nDocument Type: ration_card\nAnnual Income: 160000\n"),
                "mock_ration.txt",
            )
        },
        content_type="multipart/form-data",
    )
    assert upload_resp.status_code == 200
    parsed = upload_resp.get_json()
    assert parsed["name"] == "Savitha Rao"
    assert parsed["doc_type"] == "ration_card"
    assert parsed["stored_on_disk"] is False

    presets = get_demo_presets()
    sync_resp = client.post(
        "/api/sync-queue",
        json={
            "items": [
                {
                    "local_id": "yg_test_1",
                    "profile": presets["clean"]["profile"],
                    "documents": presets["clean"]["documents"],
                }
            ]
        },
    )
    assert sync_resp.status_code == 200
    sync_data = sync_resp.get_json()
    assert sync_data["synced_count"] == 1
    assert sync_data["results"][0]["readiness_score"] == 100
    assert sync_data["results"][0]["synced_status"] == "verified"


def test_in_memory_pdf_and_image_upload_parsing():
    from PIL import Image, ImageDraw

    # 1. In-memory PDF stream parsing
    pdf_bytes = (
        b"%PDF-1.4\n1 0 obj <<>> endobj\nstream\n"
        b"BT /F1 12 Tf 72 720 Td (Document Type: income_certificate) Tj "
        b"0 -20 Td (Name: Ramesh Kumar) Tj "
        b"0 -20 Td (Father Name: Suresh Gowda) Tj "
        b"0 -20 Td (Annual Income: Rs. 1,40,000) Tj "
        b"0 -20 Td (Valid Until: 2028-12-31) Tj ET\nendstream\n%%EOF"
    )
    pdf_res = parse_uploaded_document_in_memory("income_cert.pdf", pdf_bytes, "application/pdf")
    assert pdf_res["stored_on_disk"] is False
    assert pdf_res["doc_type"] == "income_certificate"
    assert pdf_res["name"] == "Ramesh Kumar"
    assert pdf_res["father_name"] == "Suresh Gowda"
    assert pdf_res["annual_income"] == 140000
    assert pdf_res["valid_until"] == "2028-12-31"

    # 2. In-memory PNG image upload OCR (never writes to disk)
    img = Image.new("RGB", (600, 200), "white")
    draw = ImageDraw.Draw(img)
    draw.text((20, 20), "Name: Ramesh Kumar\nFather Name: Suresh Gowda\nAnnual Income: 140000", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    before_files = set(YOJANAGRAPH_ROOT.rglob("*"))
    img_res = parse_uploaded_document_in_memory("aadhaar_scan.png", buf.getvalue(), "image/png")
    after_files = set(YOJANAGRAPH_ROOT.rglob("*"))
    assert before_files == after_files
    assert img_res["stored_on_disk"] is False
    assert img_res["doc_type"] == "aadhaar"
