import io
from pathlib import Path
import re
import sys

from cryptography.fernet import Fernet
from PIL import Image, ImageDraw, ImageFont
import pytest

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.doc_predictor import _extract_text_from_pdf_bytes  # noqa: E402
from backend.id_documents import decrypt_pan, verhoeff_checksum_digit  # noqa: E402
from backend.models import (  # noqa: E402
    init_db,
    list_activity_logs,
    list_citizen_documents,
    update_scheme_portal_info,
)


@pytest.fixture()
def vault_env(tmp_path):
    db_file = tmp_path / "test_vault.db"
    upload_dir = tmp_path / "uploads"
    fernet_key = Fernet.generate_key().decode("utf-8")

    prev_db = app.config.get("DATABASE_PATH")
    prev_up = app.config.get("UPLOAD_DIR")
    prev_demo = app.config.get("DEMO_MODE")
    prev_key = app.config.get("PAN_ENCRYPTION_KEY")

    app.config["DATABASE_PATH"] = str(db_file)
    app.config["UPLOAD_DIR"] = str(upload_dir)
    app.config["DEMO_MODE"] = False
    app.config["PAN_ENCRYPTION_KEY"] = fernet_key
    init_db(db_file)

    yield db_file, upload_dir, fernet_key

    app.config["DATABASE_PATH"] = prev_db
    app.config["UPLOAD_DIR"] = prev_up
    app.config["DEMO_MODE"] = prev_demo
    app.config["PAN_ENCRYPTION_KEY"] = prev_key


def _register_and_login(client, username="vault_student", full_name="Aarav Demo Student"):
    resp = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "password123",
            "data_consent": True,
            "profile": {
                "full_name": full_name,
                "father_name": "Kiran Demo",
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


def _render_ocr_png(lines: list[str]) -> bytes:
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 28)
    img = Image.new("RGB", (1100, 620), "white")
    draw = ImageDraw.Draw(img)
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill="black", font=font)
        y += 56
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_all_seven_document_types_via_ocr_and_manual_entry(vault_env):
    db_file, _, fernet_key = vault_env
    client = app.test_client()
    citizen = _register_and_login(client, username="seven_docs_user", full_name="Ramesh Kumar")

    # 1. OCR upload + confirm for income_certificate, caste_certificate, marks_card, residence_certificate
    ocr_cases = [
        (
            "income_certificate",
            [
                "Certificate Type: Income Certificate",
                "Name: Ramesh Kumar",
                "Father Name: Suresh Gowda",
                "Annual Income: Rs. 140000",
                "Category: OBC",
                "Issue Date: 2026-01-10",
                "Valid Until: 2029-12-31",
            ],
        ),
        (
            "caste_certificate",
            [
                "Certificate Type: Caste Certificate",
                "Name: Ramesh Kumar",
                "Father Name: Suresh Gowda",
                "Category: OBC",
                "Issue Date: 2025-04-01",
                "Valid Until: 2030-04-01",
            ],
        ),
        (
            "marks_card",
            [
                "Certificate Type: Marks Card",
                "Name: Ramesh Kumar",
                "Father Name: Suresh Gowda",
                "Date of Birth: 2006-05-14",
                "Issue Date: 2026-05-20",
            ],
        ),
        (
            "residence_certificate",
            [
                "Certificate Type: Residence Certificate",
                "Name: Ramesh Kumar",
                "Father Name: Suresh Gowda",
                "Issue Date: 2026-02-01",
                "Valid Until: 2031-02-01",
            ],
        ),
    ]

    for doc_type, lines in ocr_cases:
        png_bytes = _render_ocr_png(lines)
        ext_resp = client.post(
            "/api/uploads/extract",
            data={"file": (io.BytesIO(png_bytes), f"{doc_type}.png")},
            content_type="multipart/form-data",
        )
        assert ext_resp.status_code == 201
        ext_data = ext_resp.get_json()
        flat = ext_data["extraction"]["flat_values"]
        assert flat["certificate_type"] == doc_type
        assert flat["name"] == "Ramesh Kumar"

        conf_resp = client.post(
            f"/api/uploads/{ext_data['upload']['id']}/confirm",
            json={"confirmed": True, "fields": flat},
        )
        assert conf_resp.status_code == 200
        save_resp = client.post(
            "/api/profile-documents",
            json={**conf_resp.get_json()["confirmed_document"], "source_mode": "ocr"},
        )
        assert save_resp.status_code == 201

    # 2. Manual entry for PAN (encrypted), Aadhaar (last 4 only), and Bank Details (last 4 only)
    pan_plain = "ABCDE1234F"
    pan_resp = client.post(
        "/api/profile-documents",
        json={"doc_type": "pan", "pan_number": pan_plain, "name": "Ramesh Kumar", "source_mode": "manual"},
    )
    assert pan_resp.status_code == 201
    assert pan_resp.get_json()["document"]["data"]["masked_id"] == "ABCDE****F"
    assert "encrypted_pan" not in pan_resp.get_json()["document"]["data"]

    aadhaar_plain = "45678901234" + verhoeff_checksum_digit("45678901234")
    aadhaar_resp = client.post(
        "/api/profile-documents",
        json={"doc_type": "aadhaar", "aadhaar_number": aadhaar_plain, "name": "Ramesh Kumar", "dob": "2006-05-14", "source_mode": "manual"},
    )
    assert aadhaar_resp.status_code == 201
    assert aadhaar_resp.get_json()["document"]["data"]["masked_id"] == f"XXXX XXXX {aadhaar_plain[-4:]}"

    # Full bank account number must be rejected; last 4 digits accepted
    bad_bank = client.post(
        "/api/profile-documents",
        json={"doc_type": "bank_passbook", "bank_last4": "1234567890", "name": "Ramesh Kumar"},
    )
    assert bad_bank.status_code == 400

    bank_resp = client.post(
        "/api/profile-documents",
        json={"doc_type": "bank_passbook", "bank_last4": "6789", "ifsc": "SBIN0001234", "name": "Ramesh Kumar"},
    )
    assert bank_resp.status_code == 201
    assert bank_resp.get_json()["document"]["data"]["bank_last4"] == "6789"

    saved = list_citizen_documents(citizen["id"], db_path=db_file)
    assert {x["doc_type"] for x in saved} == {
        "aadhaar",
        "bank_passbook",
        "caste_certificate",
        "income_certificate",
        "marks_card",
        "pan",
        "residence_certificate",
    }

    # Verify PAN encrypted in DB & full Aadhaar absent from DB
    pan_item = next(x for x in saved if x["doc_type"] == "pan")
    assert decrypt_pan(pan_item["data"]["encrypted_pan"], fernet_key.encode("utf-8")) == pan_plain
    raw_db = db_file.read_bytes()
    assert aadhaar_plain.encode("utf-8") not in raw_db
    assert pan_plain.encode("utf-8") not in raw_db


def test_scheme_specific_filtering_hides_unrequested_docs_and_fields(vault_env):
    db_file, _, _ = vault_env
    client = app.test_client()
    _register_and_login(client, username="filter_student", full_name="Ramesh Kumar")

    # Save 7 documents into citizen's private profile
    client.post("/api/profile-documents", json={"doc_type": "income_certificate", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "annual_income": 140000, "valid_until": "2029-12-31"})
    client.post("/api/profile-documents", json={"doc_type": "marks_card", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "dob": "2006-05-14"})
    client.post("/api/profile-documents", json={"doc_type": "caste_certificate", "name": "Ramesh Kumar", "category": "OBC"})
    client.post("/api/profile-documents", json={"doc_type": "residence_certificate", "name": "Ramesh Kumar", "address": "Hidden Address Only"})
    client.post("/api/profile-documents", json={"doc_type": "bank_passbook", "name": "Ramesh Kumar", "bank_last4": "4321"})
    client.post("/api/profile-documents", json={"doc_type": "pan", "pan_number": "ABCDE1234F", "name": "Ramesh Kumar"})
    client.post("/api/profile-documents", json={"doc_type": "aadhaar", "aadhaar_number": "45678901234" + verhoeff_checksum_digit("45678901234"), "name": "Ramesh Kumar"})

    # Configure scheme to need ONLY income_certificate + marks_card and ONLY full_name + annual_income
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_docs=["income_certificate", "marks_card"],
        required_fields=["full_name", "annual_income"],
        db_path=db_file,
    )

    # Create application reusing saved private vault documents
    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "reuse_saved_documents": True,
            "profile": {
                "full_name": "Ramesh Kumar",
                "father_name": "Suresh Gowda",
                "age": 20,
                "annual_income": 140000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
        },
    )
    assert create_resp.status_code == 201
    app_data = create_resp.get_json()["application"]
    app_id = app_data["id"]

    # Application must contain ONLY income_certificate and marks_card
    assert {d["doc_type"] for d in app_data["documents"]} == {"income_certificate", "marks_card"}

    # Proceed & check that unrequested docs and fields DO NOT appear
    client.post(f"/proceed/{app_id}", data={"confirm_accurate": "on"})
    pack_html = client.get(f"/proceed/{app_id}").get_data(as_text=True)
    assert "Full Name" in pack_html
    assert "Annual Income" in pack_html
    assert "Residence / Domicile Certificate" not in pack_html
    assert "Caste Certificate" not in pack_html
    assert "ABCDE****F" not in pack_html
    assert "Hidden Address Only" not in pack_html
    assert "Date of Birth" not in pack_html

    pdf_text = _extract_text_from_pdf_bytes(client.get(f"/proceed/{app_id}/pdf").data)
    assert "Full Name" in pdf_text
    assert "Annual Income" in pdf_text
    assert "Caste Certificate" not in pdf_text
    assert "Residence" not in pdf_text
    assert "ABCDE****F" not in pdf_text
    assert "Identity numbers are masked. Demo fetch uses simulated data only." in pdf_text


def test_demo_fetch_found_not_found_disabled_mode_and_zero_aadhaar_leaks(vault_env):
    db_file, _, _ = vault_env
    client = app.test_client()
    citizen = _register_and_login(client, username="demo_fetch_user")

    # 1. DEMO_MODE=false: fetch button hidden entirely & endpoint blocked
    app.config["DEMO_MODE"] = False
    docs_html_off = client.get("/documents").get_data(as_text=True)
    assert 'id="demo-fetch-btn"' not in docs_html_off
    assert "Automatic data fetch is not available in this version. Please enter or upload your details." in docs_html_off
    assert client.post("/api/demo-fetch/request-otp", json={"aadhaar_number": "000011112224"}).status_code == 403

    # 2. DEMO_MODE=true: fetch button shown with Simulated fetch (demo) banner
    app.config["DEMO_MODE"] = True
    docs_html_on = client.get("/documents").get_data(as_text=True)
    assert 'id="demo-fetch-btn"' in docs_html_on
    assert "Simulated fetch (demo)" in docs_html_on
    assert "SIMULATED FETCH — DEMO DATA ONLY." in docs_html_on

    # 3. Unknown 12-digit number -> "No demo record found — please enter your details manually."
    not_found = client.post("/api/demo-fetch/request-otp", json={"aadhaar_number": "000099998888"})
    assert not_found.status_code == 404
    assert not_found.get_json()["error"] == "No demo record found — please enter your details manually."

    # 4. Known fake demo number (000011112224) -> DEMO OTP shown & auto-fills editable fields
    demo_num = "000011112224"
    req_otp = client.post("/api/demo-fetch/request-otp", json={"aadhaar_number": demo_num})
    assert req_otp.status_code == 200
    otp_data = req_otp.get_json()
    assert otp_data["label"] == "Simulated fetch (demo)"
    assert otp_data["masked_aadhaar"] == "XXXX XXXX 2224"
    assert demo_num not in str(otp_data)

    verify = client.post("/api/demo-fetch/verify-otp", json={"otp": otp_data["demo_otp"]})
    assert verify.status_code == 200
    v_data = verify.get_json()
    assert v_data["identity"]["name"] == "Aarav Demo Student"
    assert v_data["identity"]["father_name"] == "Kiran Demo"
    assert v_data["identity"]["dob"] == "2006-05-14"
    assert "Fake Village" in v_data["identity"]["address"]
    assert "SIMULATED FETCH — DEMO DATA ONLY." in v_data["banner"]

    # Save fetched Aadhaar metadata into vault (only last 4 digits kept)
    client.post(
        "/api/profile-documents",
        json={
            "doc_type": "aadhaar",
            "aadhaar_number": demo_num,
            "name": v_data["identity"]["name"],
            "father_name": v_data["identity"]["father_name"],
            "dob": v_data["identity"]["dob"],
            "address": v_data["identity"]["address"],
            "source_mode": "simulated_demo_fetch",
        },
    )

    # Create application & generate PDF
    update_scheme_portal_info("ka_ssp_merit", required_docs=["aadhaar"], db_path=db_file)
    app_id = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "reuse_saved_documents": True,
            "profile": {
                "full_name": "Aarav Demo Student",
                "father_name": "Kiran Demo",
                "age": 20,
                "annual_income": 140000,
                "gender": "Male",
                "role": "student",
                "area_type": "Rural",
            },
        },
    ).get_json()["application"]["id"]
    client.post(f"/proceed/{app_id}", data={"confirm_accurate": "on"})
    pdf_bytes = client.get(f"/proceed/{app_id}/pdf").data
    pdf_text = _extract_text_from_pdf_bytes(pdf_bytes)

    # Grep DB file, ActivityLog, session cookies, and PDF for ANY full 12-digit Aadhaar number
    full_aadhaar_re = re.compile(rb"\b0000\s*1111\s*2224\b")
    assert not full_aadhaar_re.search(db_file.read_bytes()), "Full Aadhaar leaked in SQLite DB!"
    assert not full_aadhaar_re.search(pdf_bytes), "Full Aadhaar leaked in PDF!"
    assert demo_num not in pdf_text
    assert demo_num not in str(list_activity_logs(citizen["id"], db_path=db_file))
    with client.session_transaction() as sess:
        assert demo_num not in str(dict(sess))
    assert "Identity numbers are masked. Demo fetch uses simulated data only." in pdf_text


def test_second_user_denied_access_to_first_users_vault_and_data(vault_env):
    user1 = app.test_client()
    _register_and_login(user1, username="vault_user_1", full_name="First User")
    save_resp = user1.post(
        "/api/profile-documents",
        json={"doc_type": "income_certificate", "name": "First User", "annual_income": 120000},
    )
    assert save_resp.status_code == 201
    doc_row_id = save_resp.get_json()["document"]["id"]

    # Anonymous user denied
    anon = app.test_client()
    assert anon.get("/documents").status_code == 302
    assert anon.get("/api/profile-documents").status_code == 401
    assert anon.get(f"/api/profile-documents/{doc_row_id}").status_code == 401

    # Second user denied (403) and sees empty list for their own vault
    user2 = app.test_client()
    _register_and_login(user2, username="vault_user_2", full_name="Second User")
    assert user2.get(f"/api/profile-documents/{doc_row_id}").status_code == 403
    assert user2.get("/api/profile-documents").get_json()["documents"] == []
