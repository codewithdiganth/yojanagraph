from pathlib import Path
import sys

YOJANAGRAPH_ROOT = Path(__file__).resolve().parent.parent
if str(YOJANAGRAPH_ROOT) not in sys.path:
    sys.path.insert(0, str(YOJANAGRAPH_ROOT))

from backend.app import app  # noqa: E402
from backend.engine import evaluate_eligibility, load_schemes  # noqa: E402


def test_schemes_catalog_count_and_fields():
    metadata, schemes = load_schemes()
    assert len(schemes) >= 90
    assert metadata["region"]
    required_keys = {
        "id",
        "name",
        "min_age",
        "max_age",
        "max_income",
        "gender",
        "role",
        "area_type",
        "required_docs",
        "annual_benefit_inr",
        "mutually_exclusive_with",
        "apply_url",
    }
    for scheme in schemes:
        assert required_keys.issubset(scheme.keys())
        assert scheme["apply_url"].startswith("https://")


def test_student_conflict_resolution_picks_optimal_bundle():
    profile = {
        "full_name": "Ramesh Kumar",
        "age": 20,
        "annual_income": 140000,
        "gender": "Male",
        "role": "student",
        "area_type": "Rural",
    }
    res = evaluate_eligibility(profile)
    optimal = set(res["optimal_bundle_ids"])

    # ka_ssp_merit (20000) beats ka_vidyasiri (15000) and nsp_post_matric (12000)
    assert "ka_ssp_merit" in optimal
    assert "ka_vidyasiri" not in optimal
    assert "nsp_post_matric" not in optimal

    # Non-conflicting schemes for student should also be included
    assert "ka_yuva_nidhi" in optimal
    assert "ka_gruha_jyothi" in optimal
    assert "pm_ab_ark" in optimal
    assert len(res["conflicts"]) >= 1
    assert res["total_annual_benefit_inr"] < res["naive_benefit_sum_inr"]


def test_rural_vs_urban_housing_filtering():
    rural_profile = {
        "full_name": "Savitha Rao",
        "age": 35,
        "annual_income": 160000,
        "gender": "Female",
        "role": "woman_head",
        "area_type": "Rural",
    }
    urban_profile = {**rural_profile, "area_type": "Urban"}

    rural_ids = {s["id"] for s in evaluate_eligibility(rural_profile)["eligible_schemes"]}
    urban_ids = {s["id"] for s in evaluate_eligibility(urban_profile)["eligible_schemes"]}

    assert "pmay_gramin" in rural_ids
    assert "pmay_urban" not in rural_ids
    assert "pmay_urban" in urban_ids
    assert "pmay_gramin" not in urban_ids

    # Check ineligible guidance & who_to_contact is populated
    rural_res = evaluate_eligibility(rural_profile)
    assert len(rural_res["ineligible_schemes"]) >= 1
    for item in rural_res["ineligible_schemes"]:
        assert item["match_reasons"]
        assert item["guidance"]["what_to_do"]
        assert item["guidance"]["who_to_contact"]


def test_mht_schemes_present_and_fast_evaluation():
    import time

    _, schemes = load_schemes()
    names = {s["name"] for s in schemes}
    expected_from_mht = {
        "Karnataka Udyogini Scheme",
        "Karnataka Anna Bhagya Scheme",
        "Karnataka Krishi Bhagya Scheme",
        "Karnataka Manaswini Pension Scheme",
        "Karnataka ELEVATE NxT Scheme",
        "Karnataka Shakti Scheme",
        "Karnataka Ganga Kalyana Scheme",
        "Karnataka Yeshasvini Scheme",
    }
    assert expected_from_mht.issubset(names)

    t0 = time.perf_counter()
    res = evaluate_eligibility({
        "full_name": "Basavaraj Patil",
        "age": 42,
        "annual_income": 180000,
        "gender": "Male",
        "role": "farmer",
        "area_type": "Rural",
    })
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5
    assert res["eligible_count"] >= 5


def test_api_evaluate_and_health():
    client = app.test_client()
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.get_json()["schemes_loaded"] >= 90

    eval_resp = client.post(
        "/api/evaluate",
        json={
            "profile": {
                "full_name": "Lakshmi Devi",
                "age": 68,
                "annual_income": 18000,
                "gender": "Female",
                "role": "senior_citizen",
                "area_type": "Rural",
            }
        },
    )
    assert eval_resp.status_code == 200
    data = eval_resp.get_json()
    assert data["eligible_count"] >= 4
    assert len(data["conflicts"]) >= 1
