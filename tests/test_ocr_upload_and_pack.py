import io
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import pytest

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.doc_predictor import _extract_text_from_pdf_bytes  # noqa: E402
from backend.models import init_db, update_scheme_portal_info  # noqa: E402


DEMO_DOCS_DIR = YOJANAGRAPH_ROOT / "demo_documents"


@pytest.fixture()
def isolated_upload_env(tmp_path):
    db_file = tmp_path / "test_ocr.db"
    upload_dir = tmp_path / "uploads"
    prev_db = app.config.get("DATABASE_PATH")
    prev_up = app.config.get("UPLOAD_DIR")
    prev_demo = app.config.get("DEMO_MODE")
    app.config["DATABASE_PATH"] = str(db_file)
    app.config["UPLOAD_DIR"] = str(upload_dir)
    app.config["DEMO_MODE"] = False
    init_db(db_file)
    yield db_file, upload_dir
    app.config["DATABASE_PATH"] = prev_db
    app.config["UPLOAD_DIR"] = prev_up
    app.config["DEMO_MODE"] = prev_demo


def _register_and_login(client, username="ocr_student", full_name="Ramesh Kumar"):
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
                "category": "OBC",
            },
        },
    )
    assert resp.status_code == 201
    return resp.get_json()["citizen"]


def test_secure_upload_rejects_10mb_and_exe_disguised_as_jpg(isolated_upload_env):
    _, upload_dir = isolated_upload_env
    client = app.test_client()
    _register_and_login(client, username="sec_upload_user")

    # 1. 10 MB file must be rejected (413 or 400)
    ten_mb = b"\x89PNG\r\n\x1a\n" + (b"A" * (10 * 1024 * 1024))
    resp_10mb = client.post(
        "/api/uploads/extract",
        data={"file": (io.BytesIO(ten_mb), "huge_doc.png")},
        content_type="multipart/form-data",
    )
    assert resp_10mb.status_code in (400, 413)
    assert not upload_dir.exists() or len(list(upload_dir.iterdir())) == 0

    # 2. .exe renamed to .jpg must be rejected by real content inspection
    fake_exe_jpg = b"MZ\x90\x00\x03\x00\x00\x00This program cannot be run in DOS mode."
    resp_exe = client.post(
        "/api/uploads/extract",
        data={"file": (io.BytesIO(fake_exe_jpg), "malicious_renamed.jpg")},
        content_type="multipart/form-data",
    )
    assert resp_exe.status_code == 400
    err_msg = resp_exe.get_json()["error"].lower()
    assert "disallowed" in err_msg or "executable" in err_msg or "unsupported" in err_msg
    assert not upload_dir.exists() or len(list(upload_dir.iterdir())) == 0


def test_demo_documents_ocr_extraction_and_privacy_deletion(isolated_upload_env):
    _, upload_dir = isolated_upload_env
    client = app.test_client()
    _register_and_login(client, username="demo_docs_user")

    assert DEMO_DOCS_DIR.exists(), "demo_documents folder must exist for OCR tests"

    # 1. English Income Certificate PNG (with Aadhaar number to discard)
    with (DEMO_DOCS_DIR / "sample_income_certificate.png").open("rb") as fh:
        res_inc = client.post(
            "/api/uploads/extract",
            data={"file": (fh, "sample_income_certificate.png"), "keep_file": "false"},
            content_type="multipart/form-data",
        )
    assert res_inc.status_code == 201
    inc_data = res_inc.get_json()
    assert inc_data["upload"]["file_deleted"] is True
    assert len(list(upload_dir.iterdir())) == 0  # Deleted immediately after extraction
    inc_fields = inc_data["extraction"]["fields"]
    assert inc_fields["name"]["value"] == "Ramesh Kumar"
    assert inc_fields["father_name"]["value"] == "Suresh Gowda"
    assert inc_fields["income_amount"]["value"] == "140000"
    assert inc_fields["issue_date"]["value"] == "2026-01-15"
    assert inc_fields["expiry_date"]["value"] == "2029-12-31"
    assert inc_fields["certificate_type"]["value"] == "income_certificate"
    assert inc_fields["category"]["value"] == "OBC"
    assert inc_data["extraction"]["aadhaar_discarded"] is True
    assert "4321" not in inc_data["extraction"]["raw_text_masked"]

    # 2. English Marks Card JPG
    with (DEMO_DOCS_DIR / "sample_marks_card.jpg").open("rb") as fh:
        res_marks = client.post(
            "/api/uploads/extract",
            data={"file": (fh, "sample_marks_card.jpg")},
            content_type="multipart/form-data",
        )
    assert res_marks.status_code == 201
    m_fields = res_marks.get_json()["extraction"]["fields"]
    assert m_fields["name"]["value"] == "Ramesh Kumar"
    assert m_fields["father_name"]["value"] == "Suresh Gowda"
    assert m_fields["dob"]["value"] == "2006-05-14"
    assert m_fields["issue_date"]["value"] == "2026-05-20"
    assert m_fields["certificate_type"]["value"] == "marks_card"
    # Unpresent fields must stay empty (no guessing)
    assert m_fields["income_amount"]["value"] == ""
    assert m_fields["expiry_date"]["value"] == ""

    # 3. Caste Certificate PDF (pdf2image + pytesseract)
    with (DEMO_DOCS_DIR / "sample_caste_certificate.pdf").open("rb") as fh:
        res_pdf = client.post(
            "/api/uploads/extract",
            data={"file": (fh, "sample_caste_certificate.pdf")},
            content_type="multipart/form-data",
        )
    assert res_pdf.status_code == 201
    pdf_fields = res_pdf.get_json()["extraction"]["fields"]
    assert pdf_fields["name"]["value"] == "Ramesh Kumar"
    assert pdf_fields["father_name"]["value"] == "Suresh Gowda"
    assert pdf_fields["certificate_type"]["value"] == "caste_certificate"
    assert "IIA" in pdf_fields["category"]["value"]
    assert pdf_fields["issue_date"]["value"] == "2025-06-10"
    assert pdf_fields["expiry_date"]["value"] == "2030-06-10"

    # 4. Blurry photo -> flagged blurry with zero/low confidence and no guessed fields
    with (DEMO_DOCS_DIR / "sample_blurry_photo.jpg").open("rb") as fh:
        res_blur = client.post(
            "/api/uploads/extract",
            data={"file": (fh, "sample_blurry_photo.jpg")},
            content_type="multipart/form-data",
        )
    assert res_blur.status_code == 201
    blur_ext = res_blur.get_json()["extraction"]
    assert blur_ext["is_blurry"] is True
    assert blur_ext["mean_ocr_confidence"] < 65.0

    # 5. Kannada-language document (eng+kan)
    with (DEMO_DOCS_DIR / "sample_kannada_document.png").open("rb") as fh:
        res_kn = client.post(
            "/api/uploads/extract",
            data={"file": (fh, "sample_kannada_document.png")},
            content_type="multipart/form-data",
        )
    assert res_kn.status_code == 201
    kn_ext = res_kn.get_json()["extraction"]
    assert "kan" in kn_ext["languages_used"]
    kn_fields = kn_ext["fields"]
    assert kn_fields["income_amount"]["value"] == "140000"
    assert kn_fields["certificate_type"]["value"] == "income_certificate"
    # Kannada name and father name extracted
    assert "ರಮೇಶ್" in kn_fields["name"]["value"]
    assert "ಸುರೇಶ್" in kn_fields["father_name"]["value"]


def test_mildly_blurry_photo_produces_low_confidence_and_needs_checking(isolated_upload_env):
    db_file, _ = isolated_upload_env
    client = app.test_client()
    _register_and_login(client, username="blur_check_user")

    # Render an image with moderate blur so words may parse with low confidence/sharpness
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 28)
    img = Image.new("RGB", (900, 420), "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 40), "Certificate Type: Income Certificate", fill="black", font=font)
    draw.text((40, 100), "Name: Ramesh Kumar", fill="black", font=font)
    draw.text((40, 160), "Annual Income: Rs. 140000", fill="black", font=font)
    img = img.filter(ImageFilter.GaussianBlur(radius=3.0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=60)

    ext_resp = client.post(
        "/api/uploads/extract",
        data={"file": (io.BytesIO(buf.getvalue()), "mild_blur.jpg")},
        content_type="multipart/form-data",
    )
    assert ext_resp.status_code == 201
    ext_data = ext_resp.get_json()
    assert ext_data["extraction"]["is_blurry"] is True
    upload_id = ext_data["upload"]["id"]

    # Confirm the fields (even with low OCR confidence) and verify checklist flags Needs checking (amber)
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_fields=["full_name", "father_name", "annual_income", "category", "dob"],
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
                "category": "OBC",
            },
            "documents": [],
        },
    ).get_json()["application"]["id"]

    conf_resp = client.post(
        f"/api/uploads/{upload_id}/confirm",
        json={
            "confirmed": True,
            "application_id": app_id,
            "fields": {
                "name": "Ramesh Kumar",
                "father_name": "Suresh Gowda",
                "dob": "",
                "income_amount": "140000",
                "issue_date": "2026-01-15",
                "expiry_date": "2029-12-31",
                "certificate_type": "income_certificate",
                "category": "OBC",
            },
        },
    )
    assert conf_resp.status_code == 200

    app_data = client.get(f"/api/applications/{app_id}").get_json()
    req_items = {it["field_name"]: it for it in app_data["portal_requirements"]["items"]}
    assert req_items["dob"]["status"] == "missing"
    assert req_items["dob"]["reason"] == "upload or enter this"
    assert req_items["full_name"]["status"] == "needs_checking"  # Low OCR confidence due to blur!


def test_upload_ownership_access_denied_for_other_user(isolated_upload_env):
    _, upload_dir = isolated_upload_env
    owner = app.test_client()
    _register_and_login(owner, username="upload_owner")

    with (DEMO_DOCS_DIR / "sample_income_certificate.png").open("rb") as fh:
        res = owner.post(
            "/api/uploads/extract",
            data={"file": (fh, "kept_income.png"), "keep_file": "true"},
            content_type="multipart/form-data",
        )
    assert res.status_code == 201
    upload_id = res.get_json()["upload"]["id"]
    assert res.get_json()["upload"]["file_deleted"] is False
    assert len(list(upload_dir.iterdir())) == 1

    # Stored outside static/
    assert not (YOJANAGRAPH_ROOT / "static" / "uploads").exists()

    # Owner can access kept upload
    assert owner.get(f"/uploads/{upload_id}").status_code == 200

    # Anonymous user denied
    anon = app.test_client()
    assert anon.get(f"/api/uploads/{upload_id}").status_code == 401

    # Another logged-in user denied (403)
    other = app.test_client()
    _register_and_login(other, username="other_upload_user", full_name="Other User")
    assert other.get(f"/uploads/{upload_id}").status_code == 403
    assert other.get(f"/api/uploads/{upload_id}").status_code == 403
    assert other.post(f"/api/uploads/{upload_id}/confirm", json={"confirmed": True, "fields": {}}).status_code == 403
    assert other.delete(f"/api/uploads/{upload_id}").status_code == 403


def test_required_fields_unverified_vs_verified_and_portal_ready_pack_pdf(isolated_upload_env):
    db_file, _ = isolated_upload_env
    client = app.test_client()
    _register_and_login(client, username="pack_student")

    # 1. Unverified required_fields shows exact fallback message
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
                "category": "OBC",
            },
            "documents": [
                {"doc_type": "aadhaar", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "dob": "2006-05-14"},
                {"doc_type": "income_certificate", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "annual_income": 140000, "valid_until": "2029-12-31", "category": "OBC"},
                {"doc_type": "marks_card", "name": "Ramesh Kumar", "father_name": "Suresh Gowda", "dob": "2006-05-14"},
            ],
        },
    ).get_json()["application"]["id"]

    unverified_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "Portal data requirements not yet verified for this scheme. Check the official portal." in unverified_html

    # 2. Verify required_fields on scheme -> Found (green) checklist, Copy all pack, and PDF footer
    update_scheme_portal_info(
        "ka_ssp_merit",
        required_fields=["full_name", "father_name", "dob", "annual_income", "category"],
        db_path=db_file,
    )
    proceed_res = client.post(f"/proceed/{app_id}", data={"confirm_accurate": "on"}, follow_redirects=True)
    assert proceed_res.status_code == 200
    pack_html = proceed_res.get_data(as_text=True)
    assert "Portal Data Requirements Check" in pack_html
    assert "Found" in pack_html
    assert "Copy all" in pack_html
    assert "OBC" in pack_html

    pdf_bytes = client.get(f"/proceed/{app_id}/pdf").data
    pdf_text = _extract_text_from_pdf_bytes(pdf_bytes)
    assert "Prepared by YojanaGraph. This is not an official application." in pdf_text
    assert "OBC" in pdf_text
    assert "Portal-Ready Confirmed Data Fields" in pdf_text
