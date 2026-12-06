"""
In-memory PDF Application Pack generator using ReportLab.

Generates a clean A4 PDF summary strictly in memory (io.BytesIO) with:
- Student details
- Selected scheme
- Required documents checklist
- Document check results
- Date generated
- Required non-official-submission footer
"""

from __future__ import annotations

from datetime import datetime, timezone
import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    from backend.doc_predictor import DOC_LABELS
    from backend.field_checker import build_portal_required_fields_checklist
    from backend.office_guidance import enrich_discrepancies_with_office_guidance
except ImportError:
    from doc_predictor import DOC_LABELS  # type: ignore
    from field_checker import build_portal_required_fields_checklist  # type: ignore
    from office_guidance import enrich_discrepancies_with_office_guidance  # type: ignore


PDF_FOOTER_TEXT = "Prepared by YojanaGraph. This is not an official application. Submit on the official portal."


def _draw_footer(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#475569"))
    canvas.line(18 * mm, 16 * mm, A4[0] - 18 * mm, 16 * mm)
    canvas.drawString(18 * mm, 11 * mm, PDF_FOOTER_TEXT)
    canvas.drawRightString(A4[0] - 18 * mm, 11 * mm, f"Page {doc.page}")
    canvas.restoreState()


def generate_application_pdf_bytes(
    application: dict[str, Any],
    scheme: dict[str, Any],
    generated_at: datetime | None = None,
    demo_mode: bool = False,
    id_record: dict[str, Any] | None = None,
) -> bytes:
    """Render the Application Pack PDF summary in memory and return PDF bytes."""
    now = generated_at or datetime.now(timezone.utc)
    date_generated = now.strftime("%Y-%m-%d %H:%M UTC")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=22 * mm,
        title=f"YojanaGraph Application Pack #{application['id']}",
        pageCompression=0,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "YGTitle",
        parent=styles["Heading1"],
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "YGSub",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "YGSection",
        parent=styles["Heading2"],
        fontSize=11.5,
        leading=15,
        textColor=colors.HexColor("#1e3a8a"),
        spaceBefore=10,
        spaceAfter=5,
    )
    cell_style = ParagraphStyle(
        "YGCell",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#0f172a"),
    )
    notice_style = ParagraphStyle(
        "YGNotice",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#065f46"),
        backColor=colors.HexColor("#ecfdf5"),
        borderPadding=8,
        spaceAfter=10,
    )

    fv = application.get("field_values") or {}
    docs = application.get("documents") or []
    checks = application.get("check_results") or {}
    discrepancies = enrich_discrepancies_with_office_guidance(checks.get("discrepancies") or [])
    portal_reqs = build_portal_required_fields_checklist(scheme, fv, docs, checks)

    elements: list[Any] = [
        Paragraph("YojanaGraph — Student Application Pack", title_style),
        Paragraph(
            f"Application ID: #{application['id']} &nbsp;|&nbsp; Status: <b>{application.get('status', 'Prepared for Submission')}</b> &nbsp;|&nbsp; Date Generated: {date_generated}",
            subtitle_style,
        ),
    ]
    if demo_mode and application.get("status") == "Demo Submitted (Simulated)":
        demo_banner_style = ParagraphStyle(
            "YGDemoBanner",
            parent=styles["Normal"],
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#92400e"),
            backColor=colors.HexColor("#fef3c7"),
            borderPadding=8,
            spaceAfter=8,
        )
        elements.append(
            Paragraph(
                "<b>SIMULATED: This was not sent to any government portal.</b>",
                demo_banner_style,
            )
        )
    elements.append(
        Paragraph(
            "You will log in and submit on the official portal yourself. This pack summarizes your verified details for easy entry.",
            notice_style,
        )
    )

    # 1. Student Details (when scheme has specific verified required_fields, show only those)
    if not portal_reqs.get("verified"):
        elements.append(Paragraph("1. Student / Personal Details", section_style))
        personal_rows = [
            [Paragraph("<b>Field</b>", cell_style), Paragraph("<b>Entered Value</b>", cell_style)],
            ["Full Name", Paragraph(str(fv.get("full_name", "-")), cell_style)],
            ["Father's / Guardian's Name", Paragraph(str(fv.get("father_name") or "-"), cell_style)],
            ["Age (Years)", str(fv.get("age", "-"))],
            ["Annual Income (INR)", f"Rs. {int(float(fv.get('annual_income', 0))):,}"],
            ["Gender", str(fv.get("gender", "-"))],
            ["Role / Category", f"{fv.get('role', '-')} / {fv.get('category') or '-'}"],
            ["Area Type", str(fv.get("area_type", "-"))],
        ]
        personal_table = Table(personal_rows, colWidths=[55 * mm, 119 * mm])
        personal_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
        ]))
        elements.append(personal_table)

    # 2. Selected Scheme
    elements.append(Paragraph("2. Selected Scheme", section_style))
    portal_display = scheme.get("official_url") or scheme.get("portal") or "Pending Verification"
    if str(scheme.get("status", "")).strip().lower() == "pending verification":
        portal_display = f"{portal_display} (Pending Verification)"
    scheme_rows = [
        [Paragraph("<b>Attribute</b>", cell_style), Paragraph("<b>Details</b>", cell_style)],
        ["Scheme Name", Paragraph(str(scheme.get("name", application.get("scheme_id"))), cell_style)],
        ["Level & Category", f"{scheme.get('level', '-')} · {scheme.get('category', '-')}"],
        ["Annual Benefit (INR)", f"Rs. {int(scheme.get('annual_benefit_inr', 0)):,}/yr"],
        ["Official Portal", Paragraph(str(scheme.get("portal", "-")), cell_style)],
        ["Official URL", Paragraph(str(portal_display), cell_style)],
    ]
    scheme_table = Table(scheme_rows, colWidths=[55 * mm, 119 * mm])
    scheme_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
    ]))
    elements.append(scheme_table)

    # 3. Required Documents Checklist
    elements.append(Paragraph("3. Required Documents Checklist", section_style))
    docs_by_type = {str(d.get("doc_type", "")).lower(): d for d in docs}
    required_docs = scheme.get("required_docs") or []
    checklist_rows = [[
        Paragraph("<b>Required Document</b>", cell_style),
        Paragraph("<b>Checklist Status</b>", cell_style),
        Paragraph("<b>Name & Dates on Document</b>", cell_style),
    ]]
    all_doc_keys = list(dict.fromkeys(required_docs))
    if not all_doc_keys:
        checklist_rows.append(["No documents listed", "-", "-"])
    else:
        for dk in all_doc_keys:
            label = DOC_LABELS.get(dk, {}).get("en", dk.replace("_", " ").title())
            d = docs_by_type.get(dk)
            if d:
                status_str = "[OK] Provided" if dk in required_docs else "[+] Extra Provided"
                meta_parts = [f"Name: {d.get('name') or '-'}"]
                if d.get("filename"):
                    meta_parts.append(f"File: {d['filename']}")
                if d.get("issue_date"):
                    meta_parts.append(f"Issued: {d['issue_date']}")
                if d.get("valid_until"):
                    meta_parts.append(f"Valid Until: {d['valid_until']}")
                if d.get("dob"):
                    meta_parts.append(f"DOB: {d['dob']}")
                if d.get("category"):
                    meta_parts.append(f"Category: {d['category']}")
                meta_text = " | ".join(meta_parts)
            else:
                status_str = "[ ] Missing"
                meta_text = "Not uploaded yet"
            checklist_rows.append([
                Paragraph(label, cell_style),
                Paragraph(status_str, cell_style),
                Paragraph(meta_text, cell_style),
            ])
    checklist_table = Table(checklist_rows, colWidths=[52 * mm, 36 * mm, 86 * mm])
    checklist_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
    ]))
    elements.append(checklist_table)

    # 4. Document Check Results
    elements.append(Paragraph("4. Document Check Results", section_style))
    score = checks.get("readiness_score", "--")
    risk = checks.get("risk_level", "UNKNOWN")
    verdict = checks.get("verdict_title", "Pending check")
    check_summary_rows = [
        [Paragraph("<b>Readiness Score</b>", cell_style), f"{score}% ({risk})"],
        [Paragraph("<b>Verdict</b>", cell_style), Paragraph(str(verdict), cell_style)],
        [Paragraph("<b>Problems Detected</b>", cell_style), str(len(discrepancies))],
    ]
    if application.get("continue_anyway"):
        check_summary_rows.append([
            Paragraph("<b>Student Acknowledgement</b>", cell_style),
            Paragraph("Student ticked 'Continue anyway' despite document issues.", cell_style),
        ])
    check_table = Table(check_summary_rows, colWidths=[55 * mm, 119 * mm])
    check_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
    ]))
    elements.append(check_table)

    if discrepancies:
        elements.append(Spacer(1, 5))
        prob_rows = [[
            Paragraph("<b>Severity</b>", cell_style),
            Paragraph("<b>Problem & Detail</b>", cell_style),
            Paragraph("<b>Office to Fix</b>", cell_style),
        ]]
        for item in discrepancies:
            prob_rows.append([
                Paragraph(str(item.get("severity", "warning")).upper(), cell_style),
                Paragraph(f"<b>{item.get('title', '')}</b><br/>{item.get('detail', '')}", cell_style),
                Paragraph(f"{item.get('office', '')}<br/>Helpline: {item.get('helpline', '1902')}", cell_style),
            ])
        prob_table = Table(prob_rows, colWidths=[24 * mm, 82 * mm, 68 * mm])
        prob_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#fee2e2")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#fca5a5")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ]))
        elements.append(prob_table)

    if portal_reqs.get("verified") and portal_reqs.get("pack_fields"):
        elements.append(Paragraph("5. Portal-Ready Confirmed Data Fields", section_style))
        portal_rows = [[
            Paragraph("<b>Portal Field</b>", cell_style),
            Paragraph("<b>Confirmed Value</b>", cell_style),
        ]]
        for pf in portal_reqs["pack_fields"]:
            portal_rows.append([
                Paragraph(str(pf["label"]), cell_style),
                Paragraph(str(pf["value"]), cell_style),
            ])
        portal_table = Table(portal_rows, colWidths=[65 * mm, 109 * mm])
        portal_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ]))
        elements.append(portal_table)

    req_docs_lower = {str(x).lower() for x in (scheme.get("required_docs") or [])}
    show_aadhaar = bool(id_record and id_record.get("aadhaar_format_passed") and "aadhaar" in req_docs_lower)
    show_pan = bool(id_record and id_record.get("pan_format_passed") and "pan" in req_docs_lower)
    if show_aadhaar or show_pan:
        elements.append(Paragraph("6. Identity Document Format Summary", section_style))
        id_rows = [[
            Paragraph("<b>ID Type</b>", cell_style),
            Paragraph("<b>Masked Value</b>", cell_style),
            Paragraph("<b>Check Status</b>", cell_style),
        ]]
        if show_aadhaar:
            id_rows.append([
                "Aadhaar",
                Paragraph(str(id_record.get("aadhaar_masked") or "XXXX XXXX ****"), cell_style),  # type: ignore[union-attr]
                "Format check passed",
            ])
        if show_pan:
            id_rows.append([
                "PAN",
                Paragraph(str(id_record.get("pan_masked") or "*****"), cell_style),  # type: ignore[union-attr]
                "Format check passed",
            ])
        id_table = Table(id_rows, colWidths=[40 * mm, 65 * mm, 69 * mm])
        id_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ]))
        elements.append(id_table)
        elements.append(Spacer(1, 4))
        elements.append(
            Paragraph(
                "Identity numbers are masked. Enter them yourself on the official portal.",
                cell_style,
            )
        )

    elements.append(Spacer(1, 4))
    elements.append(
        Paragraph(
            "Identity numbers are masked. Demo fetch uses simulated data only.",
            cell_style,
        )
    )

    doc.build(elements, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()
