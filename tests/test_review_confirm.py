from datetime import date
from pathlib import Path
import sys

import pytest

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.doc_predictor import _extract_text_from_pdf_bytes, get_demo_presets  # noqa: E402
from backend.models import (  # noqa: E402
    get_application_by_id,
    init_db,
    list_activity_logs,
    update_scheme_portal_info,
)


@pytest.fixture()
def isolated_db(tmp_path):
    db_file = tmp_path / "test_yojanagraph.db"
    prev_db = app.config.get("DATABASE_PATH")
    app.config["DATABASE_PATH"] = str(db_file)
    init_db(db_file)
    yield db_file
    app.config["DATABASE_PATH"] = prev_db


def _register_and_login(client, username="student1", password="pass1234", full_name="Ramesh Kumar"):
    resp = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "data_consent": True,
            "profile": {
                "full_name": full_name,
                "father_name": "Suresh Gowda",
                "age": 20,
                "annual_income": 140000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
        },
    )
    assert resp.status_code == 201
    return resp.get_json()["citizen"]


def test_complete_valid_application_flow_confirm_pack_and_pdf(isolated_db):
    client = app.test_client()
    citizen = _register_and_login(client, username="valid_student", full_name="Ramesh Kumar")
    presets = get_demo_presets()
    clean = presets["clean"]

    # Step 1: Collect everything once -> create Application linked to citizen & scheme
    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": clean["profile"],
            "documents": clean["documents"],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.get_json()["application"]
    app_id = created["id"]
    assert created["citizen_id"] == citizen["id"]
    assert created["scheme_id"] == "ka_ssp_merit"
    assert created["status"] == "Ready for Review"
    assert created["created_at"]
    assert created["updated_at"]

    # Step 2: Review page renders all 4 sections + Edit links + enabled Confirm form
    review_resp = client.get(f"/review/{app_id}")
    assert review_resp.status_code == 200
    html = review_resp.get_data(as_text=True)
    assert "Personal Details" in html
    assert "Scheme Selected" in html
    assert "Document Details" in html
    assert "Document Check Results" in html
    assert f"/applications/{app_id}/edit" in html
    assert "I confirm that the information above is correct and belongs to me." in html
    assert "Confirm and Prepare Application" in html

    # Step 3: Confirm requires checkbox
    blocked_no_cb = client.post(f"/review/{app_id}/confirm", data={})
    assert blocked_no_cb.status_code == 400

    confirm_resp = client.post(
        f"/review/{app_id}/confirm",
        data={"confirm_accurate": "on"},
        follow_redirects=True,
    )
    assert confirm_resp.status_code == 200
    pack_html = confirm_resp.get_data(as_text=True)

    # Final status must be Prepared for Submission, never Submitted
    updated_app = get_application_by_id(app_id, db_path=isolated_db)
    assert updated_app["status"] == "Prepared for Submission"
    assert updated_app["confirmed_at"]
    assert updated_app["prepared_at"]

    # ActivityLog must record Confirmed by Student and then Prepared for Submission
    logs = list_activity_logs(citizen["id"], application_id=app_id, db_path=isolated_db)
    actions = [l["action"] for l in logs]
    assert "CONFIRMED_BY_STUDENT" in actions
    assert "PREPARED_FOR_SUBMISSION" in actions
    assert actions.index("CONFIRMED_BY_STUDENT") < actions.index("PREPARED_FOR_SUBMISSION")

    # Step 4: Application pack checks
    assert "Prepared for Submission" in pack_html
    assert "You will log in and submit on the official portal yourself." in pack_html
    assert "copy-field-btn" in pack_html
    assert "How to apply" in pack_html
    assert "Application instructions not yet verified. Visit the official portal." in pack_html
    assert "Open Official Portal" in pack_html
    assert "https://ssp.karnataka.gov.in/" in pack_html

    # Step 4b: When instructions exist in DB and Pending Verification hides portal button
    update_scheme_portal_info(
        "ka_ssp_merit",
        application_instructions=["1. Log into SSP portal.", "2. Upload documents and submit."],
        status="Pending Verification",
        db_path=isolated_db,
    )
    pending_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "1. Log into SSP portal." in pending_html
    assert "2. Upload documents and submit." in pending_html
    assert "Open Official Portal" not in pending_html
    assert "Pending Verification" in pending_html

    # Step 4c: PDF generation in memory
    pdf_resp = client.get(f"/review/{app_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    pdf_bytes = pdf_resp.data
    assert pdf_bytes.startswith(b"%PDF-")
    extracted_pdf_text = _extract_text_from_pdf_bytes(pdf_bytes)
    assert "Ramesh Kumar" in extracted_pdf_text
    assert "Karnataka SSP Prize Money" in extracted_pdf_text
    assert "Prepared by YojanaGraph. This is not an official application. Submit on the official portal." in extracted_pdf_text


def test_name_mismatch_and_expired_cert_blocks_confirm_until_continue_anyway(isolated_db):
    client = app.test_client()
    _register_and_login(client, username="mismatch_student", full_name="Ramesh Kumar")
    expired_past = date(date.today().year - 1, 3, 15).isoformat()

    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": {
                "full_name": "Ramesh Kumar",
                "father_name": "Suresh Gowda",
                "age": 20,
                "annual_income": 140000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
            "documents": [
                {
                    "doc_type": "aadhaar",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "2006-05-14",
                },
                {
                    "doc_type": "income_certificate",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "annual_income": 140000,
                    "valid_until": expired_past,
                },
                {
                    "doc_type": "marks_card",
                    "name": "Suresh M",
                    "father_name": "Suresh Gowda",
                    "dob": "2006-05-14",
                },
            ],
        },
    )
    assert create_resp.status_code == 201
    app_id = create_resp.get_json()["application"]["id"]

    review_resp = client.get(f"/review/{app_id}")
    assert review_resp.status_code == 200
    html = review_resp.get_data(as_text=True)

    # Problems shown at top in red/amber with office from office_guidance.py
    assert "Fix these before applying" in html
    assert "School Principal / College Scholarship Nodal Officer" in html
    assert "Tahsildar / Revenue Inspector at Nadakacheri" in html
    assert 'id="confirm-prepare-btn" type="submit" class="btn btn-primary" disabled' in html
    assert "Continue anyway" in html

    # Confirm MUST be blocked if only confirm_accurate is ticked without continue_anyway
    blocked_resp = client.post(
        f"/review/{app_id}/confirm",
        data={"confirm_accurate": "on"},
    )
    assert blocked_resp.status_code == 400
    assert "Fix these before applying" in blocked_resp.get_data(as_text=True)
    assert get_application_by_id(app_id, db_path=isolated_db)["status"] == "Ready for Review"

    # Confirm succeeds when BOTH confirm_accurate AND continue_anyway are ticked
    allowed_resp = client.post(
        f"/review/{app_id}/confirm",
        data={"confirm_accurate": "on", "continue_anyway": "on"},
        follow_redirects=True,
    )
    assert allowed_resp.status_code == 200
    assert get_application_by_id(app_id, db_path=isolated_db)["status"] == "Prepared for Submission"


def test_edit_and_return_flow_fixes_mismatch(isolated_db):
    client = app.test_client()
    _register_and_login(client, username="edit_student", full_name="Ramesh Kumar")

    # Create application with a name mismatch on marks_card
    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": {
                "full_name": "Ramesh Kumar",
                "father_name": "Suresh Gowda",
                "age": 20,
                "annual_income": 140000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
            "documents": [
                {"doc_type": "aadhaar", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "dob": "2006-05-14"},
                {"doc_type": "income_certificate", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "annual_income": 140000, "valid_until": "2029-12-31"},
                {"doc_type": "marks_card", "name": "Wrong Name", "father_name": "Suresh Gowda", "dob": "2006-05-14"},
            ],
        },
    )
    assert create_resp.status_code == 201
    app_id = create_resp.get_json()["application"]["id"]

    # Visit Edit link from Review page
    edit_page = client.get(f"/applications/{app_id}/edit?step=documents&field=marks_card&return_to=/review/{app_id}")
    assert edit_page.status_code == 200
    assert f'value="/review/{app_id}"' in edit_page.get_data(as_text=True)

    # Submit fix on Edit page and follow redirect back to /review/<id>
    save_resp = client.post(
        f"/applications/{app_id}/edit",
        data={
            "return_to": f"/review/{app_id}",
            "full_name": "Ramesh Kumar",
            "father_name": "Suresh Gowda",
            "age": "20",
            "annual_income": "140000",
            "gender": "Male",
            "role": "student",
            "area_type": "Rural",
            "scheme_id": "ka_ssp_merit",
            "doc_count": "3",
            "doc_0_doc_type": "aadhaar",
            "doc_0_name": "Ramesh Kumar",
            "doc_0_father_name": "Suresh Gowda",
            "doc_0_dob": "2006-05-14",
            "doc_1_doc_type": "income_certificate",
            "doc_1_name": "Ramesh Kumar",
            "doc_1_father_name": "Suresh Gowda",
            "doc_1_annual_income": "140000",
            "doc_1_valid_until": "2029-12-31",
            "doc_2_doc_type": "marks_card",
            "doc_2_name": "Ramesh Kumar",
            "doc_2_father_name": "Suresh Gowda",
            "doc_2_dob": "2006-05-14",
        },
        follow_redirects=False,
    )
    assert save_resp.status_code == 302
    assert save_resp.headers["Location"].endswith(f"/review/{app_id}")

    # Verify review page now shows 100% verified with zero problems
    after_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "Fix these before applying" not in after_html
    assert "All uploaded documents match your profile cleanly." in after_html


def test_ownership_and_security_privacy_guards(isolated_db):
    client_a = app.test_client()
    _register_and_login(client_a, username="user_a", full_name="User A")
    app_resp = client_a.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": {
                "full_name": "User A",
                "father_name": "Father A",
                "age": 20,
                "annual_income": 100000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
            "documents": [],
        },
    )
    assert app_resp.status_code == 201
    app_id = app_resp.get_json()["application"]["id"]

    # Unauthenticated client must be redirected / denied
    anon_client = app.test_client()
    assert anon_client.get(f"/review/{app_id}").status_code == 302
    assert anon_client.get(f"/api/applications/{app_id}").status_code == 401

    # Another logged-in citizen (User B) must be denied with 403 on every route
    client_b = app.test_client()
    _register_and_login(client_b, username="user_b", full_name="User B")
    assert client_b.get(f"/review/{app_id}").status_code == 403
    assert client_b.post(f"/review/{app_id}/confirm", data={"confirm_accurate": "on"}).status_code == 403
    assert client_b.get(f"/review/{app_id}/pdf").status_code == 403
    assert client_b.get(f"/applications/{app_id}/edit").status_code == 403
    assert client_b.get(f"/api/applications/{app_id}").status_code == 403
    assert client_b.put(f"/api/applications/{app_id}", json={"scheme_id": "ka_vidyasiri"}).status_code == 403

    # Data consent required on registration
    no_consent = anon_client.post(
        "/api/auth/register",
        json={
            "username": "no_consent_user",
            "password": "password123",
            "data_consent": False,
            "profile": {"full_name": "Test User"},
        },
    )
    assert no_consent.status_code == 400
    assert "consent" in no_consent.get_json()["error"].lower()

    # Forbidden sensitive PII (Aadhaar number, bank account number, OTP, password) must be rejected
    bad_pii = client_a.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": {
                "full_name": "User A",
                "aadhaar_number": "1234 5678 9012",
            },
            "documents": [],
        },
    )
    assert bad_pii.status_code == 400

    bad_bank = client_a.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": {"full_name": "User A"},
            "documents": [{"doc_type": "bank_passbook", "bank_account_number": "998877665544"}],
        },
    )
    assert bad_bank.status_code == 400
