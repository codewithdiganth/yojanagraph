"""
YojanaGraph Eligibility & Conflict Knowledge Graph Engine.

Evaluates citizen profiles against Central and Karnataka welfare schemes,
identifies mutual-exclusion conflicts, and computes the optimal non-conflicting
scheme bundle (Maximum Weight Independent Set) to maximize annual benefit.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_SCHEMES_PATH = Path(__file__).resolve().parent.parent / "data" / "schemes.json"


def load_schemes(path: Path | str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load schemes dataset from JSON and return (metadata, schemes_list)."""
    target = Path(path) if path else DEFAULT_SCHEMES_PATH
    with target.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return payload.get("metadata", {}), payload.get("schemes", [])


def _check_scheme_eligibility(profile: dict[str, Any], scheme: dict[str, Any]) -> tuple[bool, list[str], list[str]]:
    """Return (is_eligible, reasons_en, reasons_kn) for a single scheme against a citizen profile."""
    reasons: list[str] = []
    reasons_kn: list[str] = []
    age = int(profile.get("age", 0))
    income = float(profile.get("annual_income", 0))
    gender = str(profile.get("gender", "All")).strip().lower()
    role = str(profile.get("role", "household")).strip().lower()
    area_type = str(profile.get("area_type", "All")).strip().lower()

    min_age = scheme.get("min_age")
    max_age = scheme.get("max_age")
    if min_age is not None and age < int(min_age):
        reasons.append(f"Age {age} is below minimum {min_age}")
        reasons_kn.append(f"ವಯಸ್ಸು {age} ಕನಿಷ್ಠ ಮಿತಿ {min_age} ಕ್ಕಿಂತ ಕಡಿಮೆಯಿದೆ")
    if max_age is not None and age > int(max_age):
        reasons.append(f"Age {age} exceeds maximum {max_age}")
        reasons_kn.append(f"ವಯಸ್ಸು {age} ಗರಿಷ್ಠ ಮಿತಿ {max_age} ಕ್ಕಿಂತ ಹೆಚ್ಚಿದೆ")

    max_income = scheme.get("max_income")
    if max_income is not None and income > float(max_income):
        reasons.append(f"Annual income ₹{int(income):,} exceeds ₹{int(max_income):,} ceiling")
        reasons_kn.append(f"ವಾರ್ಷಿಕ ಆದಾಯ ₹{int(income):,} ಮಿತಿ ₹{int(max_income):,} ಕ್ಕಿಂತ ಹೆಚ್ಚಿದೆ")

    scheme_gender = str(scheme.get("gender", "All")).strip().lower()
    if scheme_gender != "all" and gender != scheme_gender:
        reasons.append(f"Restricted to {scheme.get('gender')} applicants")
        g_kn = "ಮಹಿಳಾ" if scheme_gender == "female" else str(scheme.get("gender"))
        reasons_kn.append(f"ಇದು {g_kn} ಅರ್ಜಿದಾರರಿಗೆ ಮಾತ್ರ ಸೀಮಿತವಾಗಿದೆ")

    allowed_roles = [str(r).strip().lower() for r in scheme.get("role", [])]
    if allowed_roles and "all" not in allowed_roles and role not in allowed_roles:
        reasons.append(f"Target role is {', '.join(scheme.get('role', []))}")
        reasons_kn.append("ಈ ಯೋಜನೆಗೆ ಬೇರೆ ಅರ್ಹ ವರ್ಗದ (ಪಾತ್ರದ) ಅಗತ್ಯವಿದೆ")

    scheme_area = str(scheme.get("area_type", "All")).strip().lower()
    if scheme_area != "all" and area_type != scheme_area:
        reasons.append(f"Applicable only to {scheme.get('area_type')} areas")
        a_kn = "ಗ್ರಾಮೀಣ" if scheme_area == "rural" else "ನಗರ"
        reasons_kn.append(f"{a_kn} ಪ್ರದೇಶದ ನಿವಾಸಿಗಳಿಗೆ ಮಾತ್ರ ಅನ್ವಯಿಸುತ್ತದೆ")

    if reasons:
        return False, reasons, reasons_kn

    return True, ["Meets age, income, role, gender, and area criteria"], ["ವಯಸ್ಸು, ಆದಾಯ, ಪಾತ್ರ, ಲಿಂಗ ಮತ್ತು ಪ್ರದೇಶದ ಮಾನದಂಡಗಳಿಗೆ ಹೊಂದಿಕೆಯಾಗುತ್ತದೆ"]


def _build_ineligible_guidance(
    profile: dict[str, Any],
    scheme: dict[str, Any],
    reasons: list[str],
) -> dict[str, Any]:
    """Provide actionable next steps and who to contact when a citizen is ineligible."""
    actions_en: list[str] = []
    actions_kn: list[str] = []
    contacts: list[str] = []
    contacts_kn: list[str] = []

    joined = " ".join(reasons).lower()
    category = str(scheme.get("category", "")).lower()

    if "income" in joined:
        actions_en.append(
            "If your current family income has changed or is lower than an older certificate, apply for an updated Income Certificate; otherwise apply for higher-ceiling schemes like Gruha Jyothi or AB-ArK."
        )
        actions_kn.append(
            "ನಿಮ್ಮ ಪ್ರಸ್ತುತ ಕುಟುಂಬ ಆದಾಯ ಕಡಿಮೆಯಾಗಿದ್ದರೆ ಹೊಸ ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ ಪಡೆಯಿರಿ; ಇಲ್ಲದಿದ್ದರೆ ಗೃಹ ಜ್ಯೋತಿ ಅಥವಾ ಆಯುಷ್ಮಾನ್ ಭಾರತ್ ಯೋಜನೆಗಳಿಗೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಿ."
        )
        contacts.append("Tahsildar / Nadakacheri (Atalji Janasnehi Kendra) or Grama One")
        contacts_kn.append("ತಹಶೀಲ್ದಾರ್ / ನಾಡಕಚೇರಿ (ಅಟಲ್‌ಜಿ ಜನಸ್ನೇಹಿ ಕೇಂದ್ರ) ಅಥವಾ ಗ್ರಾಮ ಒನ್")

    if "age" in joined:
        actions_en.append(
            "Verify your Date of Birth on Aadhaar/Marks Card. If outside this scheme's age bracket, choose the matching age-tier scheme (e.g., KBOCWWB 18-60, IGNOAPS 60+, Sandhya Suraksha 65+)."
        )
        actions_kn.append(
            "ಆಧಾರ್/ಅಂಕಪಟ್ಟಿಯಲ್ಲಿ ಜನ್ಮ ದಿನಾಂಕ ಪರಿಶೀಲಿಸಿ. ವಯಸ್ಸಿನ ಮಿತಿ ಮೀರಿದ್ದರೆ ನಿಮ್ಮ ವಯಸ್ಸಿಗೆ ಸರಿಹೊಂದುವ ಪರ್ಯಾಯ ಯೋಜನೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ."
        )
        contacts.append("Grama One / Seva Sindhu Helpdesk / Revenue Pension Cell")
        contacts_kn.append("ಗ್ರಾಮ ಒನ್ / ಸೇವಾ ಸಿಂಧು ಸಹಾಯವಾಣಿ (1902) / ಪಿಂಚಣಿ ವಿಭಾಗ")

    if "restricted to female" in joined:
        actions_en.append(
            "Submit this application in the name of the eligible woman head of the household (linked to your Ration Card and NPCI-seeded bank account)."
        )
        actions_kn.append(
            "ರೇಷನ್ ಕಾರ್ಡ್ ಮತ್ತು ಬ್ಯಾಂಕ್ ಖಾತೆಗೆ ಲಿಂಕ್ ಆಗಿರುವ ಕುಟುಂಬದ ಯಜಮಾನಿ ಮಹಿಳೆಯ ಹೆಸರಿನಲ್ಲಿ ಅರ್ಜಿ ಸಲ್ಲಿಸಿ."
        )
        contacts.append("Women & Child Development Dept / Anganwadi Worker / Grama One")
        contacts_kn.append("ಮಹಿಳಾ ಮತ್ತು ಮಕ್ಕಳ ಅಭಿವೃದ್ಧಿ ಇಲಾಖೆ / ಅಂಗನವಾಡಿ ಕೇಂದ್ರ / ಗ್ರಾಮ ಒನ್")

    if "areas" in joined:
        area = str(scheme.get("area_type", ""))
        area_kn = "ಗ್ರಾಮೀಣ" if area.lower() == "rural" else "ನಗರ"
        actions_en.append(
            f"This scheme is strictly for {area} residents. Apply for the matching Rural/Urban housing counterpart or update your address proof if recently relocated."
        )
        actions_kn.append(
            f"ಈ ಯೋಜನೆ {area_kn} ಪ್ರದೇಶದ ನಿವಾಸಿಗಳಿಗೆ ಮಾತ್ರ. ನಿಮ್ಮ ಪ್ರದೇಶಕ್ಕೆ ಸರಿಹೊಂದುವ ವಸತಿ ಯೋಜನೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ."
        )
        contacts.append("Gram Panchayat (PDO) for Rural / Municipality or BBMP Housing Cell for Urban")
        contacts_kn.append("ಗ್ರಾಮ ಪಂಚಾಯಿತಿ (PDO) ಅಥವಾ ನಗರಸಭೆ / BBMP ವಸತಿ ವಿಭಾಗ")

    if "target role" in joined:
        actions_en.append(
            "This scheme requires a specific beneficiary status (e.g., active Student SSP ID, registered KBOCWWB Labour Card, or Senior Citizen status). Register in that category first if applicable."
        )
        actions_kn.append(
            "ಈ ಯೋಜನೆಗೆ ನಿರ್ದಿಷ್ಟ ವರ್ಗದ ನೋಂದಣಿ ಅಗತ್ಯವಿದೆ (ವಿದ್ಯಾರ್ಥಿ SSP ID, ಕಾರ್ಮಿಕ ಕಾರ್ಡ್ ಅಥವಾ ಹಿರಿಯ ನಾಗರಿಕ ಸ್ಥಿತಿ). ಅನ್ವಯವಾದರೆ ಮೊದಲು ನೋಂದಾಯಿಸಿ."
        )
        if "worker" in category:
            contacts.append("Karnataka Labour Dept / KBOCWWB Facilitation Desk (Helpline 155214)")
            contacts_kn.append("ಕರ್ನಾಟಕ ಕಾರ್ಮಿಕ ಇಲಾಖೆ / KBOCWWB ಸಹಾಯ ಕೇಂದ್ರ (155214)")
        elif "student" in category:
            contacts.append("College Scholarship Nodal Officer / Backward Classes & Social Welfare Dept")
            contacts_kn.append("ಕಾಲೇಜು ವಿದ್ಯಾರ್ಥಿವೇತನ ನೋಡಲ್ ಅಧಿಕಾರಿ / ಸಮಾಜ ಕಲ್ಯಾಣ ಇಲಾಖೆ")
        else:
            contacts.append("Grama One / Karnataka One / Janaspandana Helpline 1902")
            contacts_kn.append("ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ / ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ 1902")

    if not contacts:
        contacts.append("Nearest Grama One / Karnataka One / Helpline 1902")
        contacts_kn.append("ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ / ಸಹಾಯವಾಣಿ 1902")

    unique_contacts = list(dict.fromkeys(contacts))
    unique_contacts_kn = list(dict.fromkeys(contacts_kn))
    return {
        "what_to_do": " ".join(actions_en),
        "what_to_do_kn": " ".join(actions_kn),
        "who_to_contact": " · ".join(unique_contacts),
        "who_to_contact_kn": " · ".join(unique_contacts_kn),
    }


def _solve_optimal_bundle(
    eligible_schemes: list[dict[str, Any]],
    conflict_adj: dict[str, set[str]],
) -> list[str]:
    """
    Find the maximum-benefit non-conflicting subset of eligible schemes
    using connected-component decomposition + exact MWIS per conflict cluster.
    Runs in <1ms even with 100+ schemes.
    """
    n = len(eligible_schemes)
    if n == 0:
        return []

    by_id = {s["id"]: s for s in eligible_schemes}
    eligible_ids = set(by_id.keys())

    # 1. Isolated eligible schemes (no active conflicts) are always optimal
    chosen_ids: list[str] = []
    clustered_ids: list[str] = []
    local_adj: dict[str, set[str]] = {}
    for s in eligible_schemes:
        sid = s["id"]
        nbrs = {nbr for nbr in conflict_adj.get(sid, set()) if nbr in eligible_ids}
        local_adj[sid] = nbrs
        if not nbrs:
            chosen_ids.append(sid)
        else:
            clustered_ids.append(sid)

    # 2. Decompose conflicted schemes into connected components and solve exact MWIS on each
    visited: set[str] = set()
    for start_id in clustered_ids:
        if start_id in visited:
            continue
        comp: list[str] = []
        stack = [start_id]
        visited.add(start_id)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nbr in local_adj[cur]:
                if nbr not in visited:
                    visited.add(nbr)
                    stack.append(nbr)

        comp.sort()
        m = len(comp)
        idx_map = {sid: idx for idx, sid in enumerate(comp)}
        weights = [int(by_id[sid].get("annual_benefit_inr", 0)) for sid in comp]
        adj_mask = [0] * m
        for i, sid in enumerate(comp):
            for nbr in local_adj[sid]:
                adj_mask[i] |= 1 << idx_map[nbr]

        best_score = (-1, -1)
        best_mask = 0

        def dfs(pos: int, c_mask: int, b_mask: int, cur_w: int, cur_c: int) -> None:
            nonlocal best_score, best_mask
            rem_w = sum(weights[k] for k in range(pos, m) if not (b_mask & (1 << k)))
            if cur_w + rem_w < best_score[0]:
                return
            if pos == m:
                score = (cur_w, cur_c)
                if score > best_score:
                    best_score = score
                    best_mask = c_mask
                return
            if not (b_mask & (1 << pos)):
                dfs(pos + 1, c_mask | (1 << pos), b_mask | adj_mask[pos], cur_w + weights[pos], cur_c + 1)
            dfs(pos + 1, c_mask, b_mask, cur_w, cur_c)

        dfs(0, 0, 0, 0, 0)
        for i in range(m):
            if best_mask & (1 << i):
                chosen_ids.append(comp[i])

    return chosen_ids


def evaluate_eligibility(
    profile: dict[str, Any],
    schemes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Evaluate a citizen profile against all schemes, compute active conflicts,
    select the optimal non-conflicting scheme bundle, and return graph nodes/edges.
    """
    if schemes is None:
        _, schemes = load_schemes()

    by_id = {s["id"]: s for s in schemes}
    # Symmetrize mutual exclusion adjacency across the whole catalog
    conflict_adj: dict[str, set[str]] = {s["id"]: set() for s in schemes}
    for s in schemes:
        sid = s["id"]
        for other in s.get("mutually_exclusive_with", []):
            if other in by_id and other != sid:
                conflict_adj[sid].add(other)
                conflict_adj[other].add(sid)

    eligible: list[dict[str, Any]] = []
    ineligible: list[dict[str, Any]] = []

    for scheme in schemes:
        ok, reasons, reasons_kn = _check_scheme_eligibility(profile, scheme)
        entry = {
            **scheme,
            "eligible": ok,
            "match_reasons": reasons,
            "match_reasons_kn": reasons_kn,
        }
        if ok:
            eligible.append(entry)
        else:
            entry["guidance"] = _build_ineligible_guidance(profile, scheme, reasons)
            ineligible.append(entry)

    eligible_ids = {s["id"] for s in eligible}
    optimal_ids = set(_solve_optimal_bundle(eligible, conflict_adj))

    # Build unique conflict edges among eligible schemes
    seen_pairs: set[tuple[str, str]] = set()
    active_conflicts: list[dict[str, Any]] = []
    for s in eligible:
        sid = s["id"]
        conflicts_here = sorted(nbr for nbr in conflict_adj[sid] if nbr in eligible_ids)
        s["recommended"] = sid in optimal_ids
        s["conflicts_with_eligible"] = conflicts_here
        for nbr in conflicts_here:
            pair = tuple(sorted((sid, nbr)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            a, b = by_id[pair[0]], by_id[pair[1]]
            winner = a["id"] if a["id"] in optimal_ids else (b["id"] if b["id"] in optimal_ids else None)
            active_conflicts.append({
                "source": pair[0],
                "target": pair[1],
                "source_name": a["name"],
                "target_name": b["name"],
                "source_name_kn": a.get("name_kn", a["name"]),
                "target_name_kn": b.get("name_kn", b["name"]),
                "reason": a.get("conflict_reason") or b.get("conflict_reason") or "Mutually exclusive schemes.",
                "reason_kn": a.get("conflict_reason_kn") or b.get("conflict_reason_kn") or "ಪರಸ್ಪರ ಪ್ರತ್ಯೇಕ ಯೋಜನೆಗಳು.",
                "recommended_winner": winner,
            })

    optimal_schemes = [s for s in eligible if s["recommended"]]
    total_annual_benefit = sum(int(s.get("annual_benefit_inr", 0)) for s in optimal_schemes)
    naive_benefit_sum = sum(int(s.get("annual_benefit_inr", 0)) for s in eligible)

    # Deduplicated required documents for the optimal non-conflicting bundle
    docs_seen: set[str] = set()
    required_docs_union: list[str] = []
    for s in optimal_schemes:
        for doc in s.get("required_docs", []):
            if doc not in docs_seen:
                docs_seen.add(doc)
                required_docs_union.append(doc)

    # Knowledge Graph representation for interactive visualization
    citizen_label = str(profile.get("full_name") or "Citizen Profile").strip()
    nodes: list[dict[str, Any]] = [
        {
            "id": "citizen",
            "type": "citizen",
            "label": citizen_label,
            "role": profile.get("role", "household"),
            "age": int(profile.get("age", 0)),
            "annual_income": int(float(profile.get("annual_income", 0))),
            "area_type": profile.get("area_type", "Urban"),
            "gender": profile.get("gender", "All"),
        }
    ]
    edges: list[dict[str, Any]] = []

    for s in eligible:
        nodes.append({
            "id": s["id"],
            "type": "scheme",
            "label": s["name"],
            "label_kn": s.get("name_kn", s["name"]),
            "category": s["category"],
            "level": s["level"],
            "annual_benefit_inr": s["annual_benefit_inr"],
            "benefit_type": s.get("benefit_type", "direct_cash"),
            "recommended": s["recommended"],
            "has_conflict": len(s["conflicts_with_eligible"]) > 0,
            "required_docs": s.get("required_docs", []),
            "portal": s.get("portal", ""),
            "apply_url": s.get("apply_url", ""),
        })
        edges.append({
            "id": f"elig_{s['id']}",
            "source": "citizen",
            "target": s["id"],
            "type": "recommended" if s["recommended"] else "eligible_alt",
            "label": "Optimal Pick" if s["recommended"] else "Conflict Alternative",
        })

    for idx, c in enumerate(active_conflicts):
        edges.append({
            "id": f"conflict_{idx}",
            "source": c["source"],
            "target": c["target"],
            "type": "conflict",
            "label": "Mutually Exclusive",
            "reason": c["reason"],
            "reason_kn": c["reason_kn"],
        })

    return {
        "profile": profile,
        "eligible_count": len(eligible),
        "optimal_count": len(optimal_schemes),
        "eligible_schemes": eligible,
        "ineligible_schemes": ineligible,
        "optimal_bundle_ids": [s["id"] for s in optimal_schemes],
        "conflicts": active_conflicts,
        "total_annual_benefit_inr": total_annual_benefit,
        "naive_benefit_sum_inr": naive_benefit_sum,
        "conflict_savings_prevented_inr": max(0, naive_benefit_sum - total_annual_benefit),
        "required_docs_union": required_docs_union,
        "graph": {
            "nodes": nodes,
            "edges": edges,
        },
    }
