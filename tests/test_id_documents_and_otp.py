from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys

from cryptography.fernet import Fernet
import pytest

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.doc_predictor import _extract_text_from_pdf_bytes  # noqa: E402
from backend.id_documents import (  # noqa: E402
    decrypt_pan,
    verhoeff_checksum_digit,
)
from backend.models import (  # noqa: E402
    get_id_document_record,
    init_db,
    list_activity_logs,
    update_scheme_portal_info,
    verify_demo_otp_attempt,
)


@pytest.fixture()
def id_test_env(tmp_path):
    db_file = tmp_path / "test_id_docs.db"
    fernet_key = Fernet.generate_key().decode("utf-8")
    prev_db = app.config.get("DATABASE_PATH")
    prev_demo = app.config.get("DEMO_MODE")
    prev_key = app.config.get("PAN_ENCRYPTION_KEY")

    app.config["DATABASE_PATH"] = str(db_file)
    app.config["DEMO_MODE"] = False
    app.config["PAN_ENCRYPTION_KEY"] = fernet_key
    init_db(db_file)
    yield db_file, fernet_key

    app.config["DATABASE_PATH"] = prev_db
    app.config["DEMO_MODE"] = prev_demo
    app.config["PAN_ENCRYPTION_KEY"] = prev_key


def _register_and_login(client, username="id_student", full_name="Ramesh Kumar"):
    resp = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "password123",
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


def _valid_verhoeff_aadhaar(prefix11="45678901234") -> str:
    return prefix11 + verhoeff_checksum_digit(prefix11)


def test_pan_and_aadhaar_validation_encryption_masking_and_zero_full_storage(id_test_env):
    db_file, fernet_key = id_test_env
    client = app.test_client()
    citizen = _register_and_login(client, username="pan_aadhaar_user")

    # Configure scheme to require both aadhaar and pan
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_docs=["aadhaar", "pan", "income_certificate", "marks_card"],
        db_path=db_file,
    )

    app_id = client.post(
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
                {"doc_type": "marks_card", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "dob": "2006-05-14"},
            ],
        },
    ).get_json()["application"]["id"]

    # Review page asks for PAN & Aadhaar and shows consent line
    rev_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "We use this only to prepare your application. Aadhaar is never stored in full." in rev_html
    assert 'name="aadhaar_number"' in rev_html
    assert 'name="pan_number"' in rev_html
    assert "Identity verification is not available in this version." not in rev_html  # shown after format check

    # Invalid PAN rejected
    bad_pan = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={"pan_number": "12345ABCDE", "pan_name": "Ramesh Kumar"},
    )
    assert bad_pan.status_code == 400
    assert "PAN" in bad_pan.get_json()["error"]

    # Invalid Aadhaar Verhoeff checksum rejected
    valid_aadhaar = _valid_verhoeff_aadhaar("45678901234")
    last_digit_bad = str((int(valid_aadhaar[-1]) + 1) % 10)
    invalid_aadhaar = valid_aadhaar[:-1] + last_digit_bad
    bad_aadhaar = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={"aadhaar_number": invalid_aadhaar, "aadhaar_name": "Ramesh Kumar"},
    )
    assert bad_aadhaar.status_code == 400
    assert "Verhoeff" in bad_aadhaar.get_json()["error"]

    # Valid PAN + valid Aadhaar pass format check
    valid_pan = "ABCDE1234F"
    ok_resp = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={
            "aadhaar_number": valid_aadhaar,
            "aadhaar_name": "Ramesh Kumar",
            "pan_number": valid_pan,
            "pan_name": "Ramesh Kumar",
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.get_json()
    assert body["status_label"] == "Format check passed"
    assert body["id_record"]["aadhaar_masked"] == f"XXXX XXXX {valid_aadhaar[-4:]}"
    assert body["id_record"]["pan_masked"] == "ABCDE****F"
    assert body["otp_message"] == "Identity verification is not available in this version."

    # Confirm encrypted PAN stored in DB decrypts to valid_pan, while plaintext PAN & full Aadhaar NEVER appear in DB or ActivityLog
    rec = get_id_document_record(app_id, db_path=db_file)
    assert rec["pan_encrypted"] != valid_pan
    assert decrypt_pan(rec["pan_encrypted"], fernet_key.encode("utf-8")) == valid_pan

    raw_db_bytes = db_file.read_bytes()
    assert valid_aadhaar.encode("utf-8") not in raw_db_bytes
    assert valid_aadhaar[:8].encode("utf-8") not in raw_db_bytes
    assert valid_pan.encode("utf-8") not in raw_db_bytes

    logs = list_activity_logs(citizen["id"], application_id=app_id, db_path=db_file)
    logs_blob = str(logs)
    assert valid_aadhaar not in logs_blob
    assert valid_aadhaar[-4:] not in logs_blob  # No ID numbers in ActivityLog!
    assert valid_pan not in logs_blob
    assert "ABCDE****F" not in logs_blob

    # Confirm & check Application Pack + PDF
    client.post(f"/proceed/{app_id}", data={"confirm_accurate": "on"})
    pack_html = client.get(f"/proceed/{app_id}").get_data(as_text=True)
    assert f"XXXX XXXX {valid_aadhaar[-4:]}" in pack_html
    assert "ABCDE****F" in pack_html
    assert "Format check passed" in pack_html
    assert "Type your full Aadhaar number yourself on the official portal." in pack_html
    assert valid_aadhaar not in pack_html
    assert valid_pan not in pack_html

    pdf_bytes = client.get(f"/proceed/{app_id}/pdf").data
    assert valid_aadhaar.encode("utf-8") not in pdf_bytes
    assert valid_pan.encode("utf-8") not in pdf_bytes
    pdf_text = _extract_text_from_pdf_bytes(pdf_bytes)
    assert "Identity numbers are masked. Enter them yourself on the official portal." in pdf_text
    assert f"XXXX XXXX {valid_aadhaar[-4:]}" in pdf_text
    assert "ABCDE****F" in pdf_text
    assert "Format check passed" in pdf_text
    assert valid_aadhaar not in pdf_text
    assert valid_pan not in pdf_text


def test_id_name_mismatch_shows_exact_pan_and_aadhaar_offices(id_test_env):
    db_file, _ = id_test_env
    client = app.test_client()
    _register_and_login(client, username="id_mismatch_user")
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_docs=["aadhaar", "pan"],
        db_path=db_file,
    )
    app_id = client.post(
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
            "documents": [],
        },
    ).get_json()["application"]["id"]

    res = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={
            "aadhaar_number": _valid_verhoeff_aadhaar("77889900112"),
            "aadhaar_name": "Different Person",
            "pan_number": "PQRSX5678K",
            "pan_name": "Another Name",
        },
    )
    assert res.status_code == 200
    review_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "UIDAI myAadhaar portal or Aadhaar Seva Kendra" in review_html
    assert "NSDL or UTIITSL PAN services" in review_html


def test_demo_otp_expiry_3_attempts_and_normal_mode_gate(id_test_env):
    db_file, _ = id_test_env
    client = app.test_client()
    citizen = _register_and_login(client, username="otp_user")
    update_scheme_portal_info("ka_ssp_merit", required_docs=["aadhaar"], db_path=db_file)

    app_id = client.post(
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
            "documents": [],
        },
    ).get_json()["application"]["id"]

    # Normal mode: DEMO OTP endpoint blocked
    app.config["DEMO_MODE"] = False
    assert client.post(f"/api/applications/{app_id}/demo-otp", json={"otp": "123456"}).status_code == 403

    # Demo mode ON: format check generates 6-digit DEMO OTP stored as salted hash
    app.config["DEMO_MODE"] = True
    gen_resp = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={"aadhaar_number": _valid_verhoeff_aadhaar("99887766554"), "aadhaar_name": "Ramesh Kumar"},
    )
    assert gen_resp.status_code == 200
    gen_data = gen_resp.get_json()
    demo_otp = gen_data["demo_otp"]
    assert len(demo_otp) == 6 and demo_otp.isdigit()
    assert gen_data["demo_otp_banner"] == "DEMO ONLY: this OTP is simulated and no real verification happens"

    # Plaintext OTP must NOT appear in SQLite DB or ActivityLog
    assert demo_otp.encode("utf-8") not in db_file.read_bytes()

    # 3 wrong attempts allowed; 4th attempt (even with correct OTP) is BLOCKED
    wrong_otp = "000000" if demo_otp != "000000" else "999999"
    for _ in range(3):
        r = client.post(f"/api/applications/{app_id}/demo-otp", json={"otp": wrong_otp})
        assert r.status_code == 400
    fourth_blocked = client.post(f"/api/applications/{app_id}/demo-otp", json={"otp": demo_otp})
    assert fourth_blocked.status_code == 400
    assert "Maximum OTP attempts (3)" in fourth_blocked.get_json()["error"]

    # Generate a fresh DEMO OTP and test 5-minute expiry
    gen_resp2 = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={"aadhaar_number": _valid_verhoeff_aadhaar("99887766554"), "aadhaar_name": "Ramesh Kumar"},
    )
    demo_otp2 = gen_resp2.get_json()["demo_otp"]
    future_time = datetime.now(timezone.utc) + timedelta(minutes=5, seconds=5)
    with pytest.raises(ValueError, match="expired"):
        verify_demo_otp_attempt(app_id, citizen["id"], demo_otp2, now_dt=future_time, db_path=db_file)

    # Generate fresh DEMO OTP and complete within window
    gen_resp3 = client.post(
        f"/api/applications/{app_id}/id-documents",
        json={"aadhaar_number": _valid_verhoeff_aadhaar("99887766554"), "aadhaar_name": "Ramesh Kumar"},
    )
    demo_otp3 = gen_resp3.get_json()["demo_otp"]
    ok_otp = client.post(f"/api/applications/{app_id}/demo-otp", json={"otp": demo_otp3})
    assert ok_otp.status_code == 200
    assert ok_otp.get_json()["demo_otp_completed"] is True


def test_scheme_without_pan_or_aadhaar_and_unverified_docs_and_ownership(id_test_env):
    db_file, _ = id_test_env
    owner = app.test_client()
    _register_and_login(owner, username="no_id_owner")

    # 1. Scheme without PAN or Aadhaar (only income_certificate + marks_card)
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_docs=["income_certificate", "marks_card"],
        db_path=db_file,
    )
    app_id = owner.post(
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
            "documents": [],
        },
    ).get_json()["application"]["id"]

    rev_html = owner.get(f"/review/{app_id}").get_data(as_text=True)
    assert 'name="aadhaar_number"' not in rev_html
    assert 'name="pan_number"' not in rev_html
    assert "does not require PAN or Aadhaar" in rev_html
    assert owner.post(
        f"/api/applications/{app_id}/id-documents",
        json={"pan_number": "ABCDE1234F"},
    ).status_code == 400

    # 2. Scheme with empty/unverified required_docs -> shows Required documents not yet verified
    update_scheme_portal_info("ka_ssp_merit", required_docs=[], db_path=db_file)
    unver_html = owner.get(f"/review/{app_id}").get_data(as_text=True)
    assert "Required documents not yet verified" in unver_html
    assert 'name="aadhaar_number"' not in unver_html
    assert 'name="pan_number"' not in unver_html

    # 3. Ownership check: another user denied (403)
    other = app.test_client()
    _register_and_login(other, username="other_id_user", full_name="Other User")
    assert other.post(
        f"/api/applications/{app_id}/id-documents",
        json={"pan_number": "ABCDE1234F"},
    ).status_code == 403
    app.config["DEMO_MODE"] = True
    assert other.post(f"/api/applications/{app_id}/demo-otp", json={"otp": "123456"}).status_code == 403
