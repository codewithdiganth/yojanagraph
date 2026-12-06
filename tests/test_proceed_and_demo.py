from pathlib import Path
import sys

import pytest

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.config import Config  # noqa: E402
from backend.doc_predictor import _extract_text_from_pdf_bytes, get_demo_presets  # noqa: E402
from backend.models import (  # noqa: E402
    get_application_by_id,
    init_db,
    list_activity_logs,
    update_scheme_portal_info,
)


@pytest.fixture()
def isolated_env(tmp_path):
    db_file = tmp_path / "test_proceed.db"
    prev_db = app.config.get("DATABASE_PATH")
    prev_demo = app.config.get("DEMO_MODE")
    app.config["DATABASE_PATH"] = str(db_file)
    app.config["DEMO_MODE"] = False
    init_db(db_file)
    yield db_file
    app.config["DATABASE_PATH"] = prev_db
    app.config["DEMO_MODE"] = prev_demo


def _register_and_login(client, username="proceed_user", full_name="Ramesh Kumar"):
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


def test_default_demo_mode_is_false():
    assert Config.DEMO_MODE is False


def test_valid_application_goes_straight_to_proceed_and_prepares_pack(isolated_env):
    client = app.test_client()
    citizen = _register_and_login(client, username="clean_proceed_user")
    clean = get_demo_presets()["clean"]

    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": clean["profile"],
            "documents": clean["documents"],
        },
    )
    assert create_resp.status_code == 201
    payload = create_resp.get_json()
    app_id = payload["application"]["id"]

    # When all checks pass, flow skips /review and goes straight to /proceed/<id>
    assert payload["has_problems"] is False
    assert payload["next_url"] == f"/proceed/{app_id}"

    # 1-3: /proceed/<id> renders summary card, disabled Proceed button, and View full details link
    proceed_page = client.get(f"/proceed/{app_id}")
    assert proceed_page.status_code == 200
    html = proceed_page.get_data(as_text=True)
    assert "Ramesh Kumar" in html
    assert "Karnataka SSP Prize Money" in html
    assert "All checks passed" in html
    assert "I confirm the information is correct and belongs to me." in html
    assert f'href="/review/{app_id}"' in html
    assert "View full details" in html
    assert 'id="proceed-submit-btn"' in html
    assert "disabled" in html

    # Proceed blocked if checkbox is not ticked
    blocked = client.post(f"/proceed/{app_id}", data={})
    assert blocked.status_code == 400
    assert get_application_by_id(app_id, db_path=isolated_env)["status"] == "Ready for Review"

    # 4-5: Proceed succeeds when checkbox is ticked
    ok_resp = client.post(
        f"/proceed/{app_id}",
        data={"confirm_accurate": "on"},
        follow_redirects=True,
    )
    assert ok_resp.status_code == 200
    success_html = ok_resp.get_data(as_text=True)
    assert "Your application is ready" in success_html
    assert "Prepared for Submission" in success_html
    assert "Download PDF Summary" in success_html
    assert "Copy Fields Pack" in success_html
    assert "Required Documents Checklist" in success_html
    assert "Optional: open the official portal" in success_html
    # Normal mode must NOT show Simulate Submission button
    assert "Simulate Submission" not in success_html
    assert "SIMULATED:" not in success_html

    # Status and ActivityLog
    updated_app = get_application_by_id(app_id, db_path=isolated_env)
    assert updated_app["status"] == "Prepared for Submission"
    logs = list_activity_logs(citizen["id"], application_id=app_id, db_path=isolated_env)
    assert [l["action"] for l in logs] == [
        "APPLICATION_CREATED",
        "CONFIRMED_BY_STUDENT",
        "PREPARED_FOR_SUBMISSION",
    ]

    # Pending Verification hides optional official portal link
    update_scheme_portal_info("ka_ssp_merit", status="Pending Verification", db_path=isolated_env)
    pending_html = client.get(f"/proceed/{app_id}").get_data(as_text=True)
    assert "Optional: open the official portal" not in pending_html

    # PDF in normal mode must NOT contain simulated banner
    pdf_resp = client.get(f"/proceed/{app_id}/pdf")
    assert pdf_resp.status_code == 200
    pdf_text = _extract_text_from_pdf_bytes(pdf_resp.data)
    assert "SIMULATED: This was not sent to any government portal." not in pdf_text


def test_mismatch_application_does_not_skip_to_proceed_and_blocks_confirm(isolated_env):
    client = app.test_client()
    _register_and_login(client, username="mismatch_proceed_user")
    mismatch = get_demo_presets()["mismatch"]

    create_resp = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": mismatch["profile"],
            "documents": mismatch["documents"],
        },
    )
    assert create_resp.status_code == 201
    payload = create_resp.get_json()
    app_id = payload["application"]["id"]

    # Must NOT skip review when there is a problem
    assert payload["has_problems"] is True
    assert payload["next_url"] == f"/review/{app_id}"

    # Direct GET /proceed/<id> redirects back to /review/<id>
    direct_proceed = client.get(f"/proceed/{app_id}", follow_redirects=False)
    assert direct_proceed.status_code == 302
    assert direct_proceed.headers["Location"].endswith(f"/review/{app_id}")

    # /review/<id> keeps red/amber banner + office guidance + Confirm blocked
    review_html = client.get(f"/review/{app_id}").get_data(as_text=True)
    assert "Fix these before applying" in review_html
    assert "School Principal / College Scholarship Nodal Officer" in review_html
    assert 'id="confirm-prepare-btn" type="submit" class="btn btn-primary" disabled' in review_html

    blocked_confirm = client.post(f"/review/{app_id}/confirm", data={"confirm_accurate": "on"})
    assert blocked_confirm.status_code == 400


def test_proceed_ownership_denied_for_other_user(isolated_env):
    client_owner = app.test_client()
    _register_and_login(client_owner, username="owner_student")
    clean = get_demo_presets()["clean"]
    app_id = client_owner.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": clean["profile"],
            "documents": clean["documents"],
        },
    ).get_json()["application"]["id"]

    # Anonymous user redirected
    anon = app.test_client()
    assert anon.get(f"/proceed/{app_id}").status_code == 302

    # Different logged-in user denied (403)
    other = app.test_client()
    _register_and_login(other, username="other_student", full_name="Other Student")
    assert other.get(f"/proceed/{app_id}").status_code == 403
    assert other.post(f"/proceed/{app_id}", data={"confirm_accurate": "on"}).status_code == 403
    assert other.get(f"/proceed/{app_id}/pdf").status_code == 403

    app.config["DEMO_MODE"] = True
    assert other.post(f"/proceed/{app_id}/simulate").status_code == 403


def test_demo_mode_off_and_on_with_simulated_submission_and_pdf_banner(isolated_env):
    client = app.test_client()
    citizen = _register_and_login(client, username="demo_student")
    clean = get_demo_presets()["clean"]
    app_id = client.post(
        "/api/applications",
        json={
            "scheme_id": "ka_ssp_merit",
            "profile": clean["profile"],
            "documents": clean["documents"],
        },
    ).get_json()["application"]["id"]

    # Proceed first to reach success screen
    assert client.post(
        f"/proceed/{app_id}",
        data={"confirm_accurate": "on"},
        follow_redirects=True,
    ).status_code == 200

    # DEMO_MODE=false: Simulate Submission button absent and endpoint denied
    app.config["DEMO_MODE"] = False
    normal_html = client.get(f"/proceed/{app_id}").get_data(as_text=True)
    assert "Simulate Submission" not in normal_html
    assert client.post(f"/proceed/{app_id}/simulate").status_code == 403

    # DEMO_MODE=true: Simulate Submission button appears and works
    app.config["DEMO_MODE"] = True
    demo_html = client.get(f"/proceed/{app_id}").get_data(as_text=True)
    assert "Simulate Submission" in demo_html

    sim_resp = client.post(f"/proceed/{app_id}/simulate", follow_redirects=True)
    assert sim_resp.status_code == 200
    sim_html = sim_resp.get_data(as_text=True)
    assert "Demo Submitted (Simulated)" in sim_html
    assert "SIMULATED: This was not sent to any government portal." in sim_html

    # Verify ActivityLog recorded DEMO_SUBMITTED_SIMULATED
    logs = list_activity_logs(citizen["id"], application_id=app_id, db_path=isolated_env)
    assert logs[-1]["action"] == "DEMO_SUBMITTED_SIMULATED"
    assert logs[-1]["status_to"] == "Demo Submitted (Simulated)"

    # PDF in demo mode includes the simulated banner
    pdf_demo = _extract_text_from_pdf_bytes(client.get(f"/proceed/{app_id}/pdf").data)
    assert "SIMULATED: This was not sent to any government portal." in pdf_demo

    # PDF when demo mode is off does NOT include the simulated banner
    app.config["DEMO_MODE"] = False
    pdf_normal = _extract_text_from_pdf_bytes(client.get(f"/proceed/{app_id}/pdf").data)
    assert "SIMULATED: This was not sent to any government portal." not in pdf_normal
