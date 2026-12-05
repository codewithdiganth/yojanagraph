"""
YojanaGraph Pre-Submission Document-Mismatch Predictor.

Privacy-First Architecture:
- Processes uploaded mock/synthetic documents strictly in memory.
- Never writes uploaded images, PDFs, or raw PII to disk or external databases.
- Supports optional Gemini API extraction when GEMINI_API_KEY is configured,
  with a 100% deterministic regex/JSON parser and fuzzy-matching fallback.
"""

from __future__ import annotations

import base64
from datetime import date, datetime
from difflib import SequenceMatcher
import io
import json
import os
import re
import subprocess
from typing import Any
import zlib

from PIL import Image
import requests

try:
    from rapidfuzz import fuzz as _rapidfuzz  # type: ignore

    HAS_RAPIDFUZZ = True
except ImportError:  # pragma: no cover - fallback tested directly
    _rapidfuzz = None
    HAS_RAPIDFUZZ = False


DOC_LABELS: dict[str, dict[str, str]] = {
    "aadhaar": {"en": "Aadhaar Card", "kn": "ಆಧಾರ್ ಕಾರ್ಡ್"},
    "income_certificate": {"en": "Income Certificate", "kn": "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ"},
    "caste_certificate": {"en": "Caste Certificate", "kn": "ಜಾತಿ ಪ್ರಮಾಣಪತ್ರ"},
    "marks_card": {"en": "Marks Card / Study Certificate", "kn": "ಅಂಕಪಟ್ಟಿ / ವ್ಯಾಸಂಗ ಪ್ರಮಾಣಪತ್ರ"},
    "age_proof": {"en": "Age / Birth Proof", "kn": "ವಯಸ್ಸಿನ / ಜನನ ಪ್ರಮಾಣಪತ್ರ"},
    "labour_card": {"en": "Labour Welfare Card", "kn": "ಕಾರ್ಮಿಕ ಕಲ್ಯಾಣ ಕಾರ್ಡ್"},
    "ration_card": {"en": "Ration Card (BPL/APL)", "kn": "ರೇಷನ್ ಕಾರ್ಡ್ (BPL/APL)"},
    "bank_passbook": {"en": "Bank Passbook (NPCI/DBT Seeded)", "kn": "ಬ್ಯಾಂಕ್ ಪಾಸ್‌ಬುಕ್ (DBT ಲಿಂಕ್)"},
}


def normalize_name(name: str) -> str:
    """Normalize honorifics, punctuation, and whitespace for fuzzy comparison."""
    cleaned = re.sub(r"\b(mr|mrs|ms|smt|sri|shri|kumari|dr)\.?\b", " ", name.lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return " ".join(cleaned.split())


def fuzzy_name_similarity(name_a: str, name_b: str) -> float:
    """
    Compute token-sorted fuzzy similarity (0.0 to 100.0).
    Uses rapidfuzz when available, with a deterministic SequenceMatcher fallback.
    """
    norm_a = normalize_name(name_a)
    norm_b = normalize_name(name_b)
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 100.0

    if HAS_RAPIDFUZZ and _rapidfuzz is not None:
        return float(round(_rapidfuzz.token_sort_ratio(norm_a, norm_b), 1))

    sorted_a = " ".join(sorted(norm_a.split()))
    sorted_b = " ".join(sorted(norm_b.split()))
    ratio = SequenceMatcher(None, sorted_a, sorted_b).ratio() * 100.0
    return float(round(ratio, 1))


def _parse_date(value: str | None) -> date | None:
    """Parse common ISO or Indian DD/MM/YYYY date strings."""
    if not value:
        return None
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _infer_doc_type(text: str, filename: str = "") -> str:
    combined = f"{filename} {text}".lower()
    mapping = [
        ("aadhaar", ["aadhaar", "aadhar", "uidai"]),
        ("income_certificate", ["income certificate", "annual income", "tahsildar", "income_cert"]),
        ("caste_certificate", ["caste certificate", "category", "caste_cert", "sc/st", "obc"]),
        ("marks_card", ["marks card", "marksheet", "sslc", "puc", "cgpa", "percentage", "marks_card"]),
        ("labour_card", ["labour card", "kbocwwb", "construction worker", "labour_card"]),
        ("ration_card", ["ration card", "bpl", "apl", "antyodaya", "ration_card"]),
        ("bank_passbook", ["passbook", "ifsc", "account no", "bank_passbook"]),
        ("age_proof", ["birth certificate", "age proof", "age_proof"]),
    ]
    for doc_type, keywords in mapping:
        if any(kw in combined for kw in keywords):
            return doc_type
    return "unknown"


def _extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract readable text from uncompressed and FlateDecode PDF streams in memory."""
    chunks: list[str] = []

    def _collect_pdf_operators(data: bytes) -> None:
        text = data.decode("latin-1", errors="ignore")
        # Extract literal strings inside (...) before Tj/TJ operators
        for m in re.finditer(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", text):
            val = m.group(1)
            val = val.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
            if sum(ch.isalnum() or ch.isspace() for ch in val) >= max(2, len(val) * 0.5):
                chunks.append(val)

    _collect_pdf_operators(pdf_bytes)

    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.DOTALL):
        raw_stream = m.group(1)
        try:
            decompressed = zlib.decompress(raw_stream)
            _collect_pdf_operators(decompressed)
        except Exception:
            continue

    combined = "\n".join(chunks).strip()
    if combined:
        return combined

    # Fallback: readable ASCII runs
    ascii_runs = re.findall(rb"[A-Za-z0-9:/.,\- ]{4,}", pdf_bytes)
    return "\n".join(r.decode("ascii", errors="ignore") for r in ascii_runs[:200])


def _ocr_image_bytes_winrt(image_bytes: bytes) -> str:
    """
    Run Windows built-in WinRT OCR strictly in memory (zero disk writes).
    Normalizes any image format via Pillow BytesIO before OCR.
    """
    if os.name != "nt":
        return ""
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            # Upscale small scans slightly for sharper OCR accuracy
            if img.width < 900:
                scale = max(1.5, 900 / max(1, img.width))
                img = img.resize((int(img.width * scale), int(img.height * scale)))
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64_img = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""

    ps_script = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(6000) | Out-Null
    return $netTask.Result
}
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null
$bytes = [Convert]::FromBase64String($env:YG_OCR_B64)
$ms = New-Object System.IO.MemoryStream(,$bytes)
$ras = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $ocr) { exit 0 }
$res = Await ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($ln in $res.Lines) { Write-Output $ln.Text }
"""
    try:
        encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
        env = os.environ.copy()
        env["YG_OCR_B64"] = b64_img
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-EncodedCommand", encoded],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        return ""
    return ""


def _mask_sensitive_numbers(text: str) -> str:
    """Mask 12-digit Aadhaar-like numbers before returning any text preview."""
    masked = re.sub(r"\b(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})\b", r"XXXX XXXX \3", text)
    return masked[:600].strip()


def _deterministic_extract_text(
    raw_text: str,
    filename: str = "",
    extraction_mode: str = "deterministic_fallback",
) -> dict[str, Any]:
    """Deterministically extract structured fields from JSON, OCR text, or key-value text."""
    stripped = raw_text.strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            return {
                "doc_type": data.get("doc_type") or _infer_doc_type(stripped, filename),
                "name": data.get("name", ""),
                "father_name": data.get("father_name", ""),
                "dob": data.get("dob", ""),
                "annual_income": data.get("annual_income"),
                "issue_date": data.get("issue_date", ""),
                "valid_until": data.get("valid_until", ""),
                "raw_text_preview": _mask_sensitive_numbers(stripped),
                "extraction_mode": extraction_mode,
            }
        except json.JSONDecodeError:
            pass

    def find_field(patterns: list[str]) -> str:
        stop_labels = r"(?=\s+(?:father(?:'s)?\s*name|guardian\s*name|dob|date\s*of\s*birth|annual\s*income|family\s*income|valid\s*until|valid\s*upto|valid\s*till|issue\s*date|doc(?:ument)?\s*type)\s*[:=-]|$)"
        for pat in patterns:
            m = re.search(pat, raw_text, re.IGNORECASE | re.MULTILINE)
            if m:
                val = re.split(stop_labels, m.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
                return re.sub(r"\s+", " ", val).strip(" :,-.")
        return ""

    name = find_field([
        r"(?:full\s*name|applicant\s*name|candidate\s*name|name\s*of\s*candidate|name|applicant)\s*[:=-]\s*([^\r\n,;]+)",
        r"certify\s+that\s+(?:sri|smt|kum|mr|ms|shri)?\.?\s*([A-Za-z][A-Za-z\s.]{2,40}?)(?:\s+(?:s/o|d/o|w/o|son\s+of|daughter\s+of)|,|\r|\n)",
    ])
    father_name = find_field([
        r"(?:father(?:'s)?\s*name|guardian\s*name|father)\s*[:=-]\s*([^\r\n,;]+)",
        r"(?:\b[SDWC]/[Oo]\b|son\s+of|daughter\s+of|wife\s+of)\s*[:=-]?\s*([A-Za-z][A-Za-z\s.]{2,40}?)(?:,|\r|\n|$)",
    ])
    dob = find_field([
        r"(?:dob|date\s*of\s*birth|birth\s*date|d\.o\.b)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])
    income_raw = find_field([
        r"(?:annual\s*income|total\s*annual\s*income|family\s*income|income)\s*[:=-]?\s*(?:rs\.?|inr|₹)?\s*([0-9,]+)",
    ])
    issue_date = find_field([
        r"(?:issue\s*date|issued\s*on|date\s*of\s*issue)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])
    valid_until = find_field([
        r"(?:valid\s*until|valid\s*upto|valid\s*till|expiry\s*date|expires)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])
    doc_type_raw = find_field([r"(?:doc(?:ument)?\s*type)\s*[:=-]\s*([a-zA-Z_ ]+)"])

    # Fallback Aadhaar/layout heuristic: line directly above DOB/YOB if Name label wasn't printed
    if not name and dob:
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if ("dob" in ln.lower() or dob in ln) and idx > 0:
                cand = lines[idx - 1]
                if (
                    2 <= len(cand) <= 45
                    and re.match(r"^[A-Za-z.\s]+$", cand)
                    and not any(k in cand.lower() for k in ("government", "india", "karnataka", "authority", "unique"))
                ):
                    name = cand
                    break

    annual_income = None
    if income_raw:
        digits = re.sub(r"[^0-9]", "", income_raw)
        if digits:
            annual_income = int(digits)

    doc_type = doc_type_raw.lower().replace(" ", "_") if doc_type_raw else _infer_doc_type(raw_text, filename)
    return {
        "doc_type": doc_type,
        "name": name,
        "father_name": father_name,
        "dob": dob.strip(),
        "annual_income": annual_income,
        "issue_date": issue_date.strip(),
        "valid_until": valid_until.strip(),
        "raw_text_preview": _mask_sensitive_numbers(raw_text),
        "extraction_mode": extraction_mode,
    }


def _extract_with_gemini(content_bytes: bytes, mime_type: str, filename: str) -> dict[str, Any] | None:
    """Optional Gemini extraction in memory when GEMINI_API_KEY is configured."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    prompt = (
        "Extract Indian welfare document fields into strict JSON with keys: "
        "doc_type (one of aadhaar, income_certificate, caste_certificate, marks_card, age_proof, "
        "labour_card, ration_card, bank_passbook), name, father_name, dob (YYYY-MM-DD or empty), "
        "annual_income (integer INR or null), issue_date (YYYY-MM-DD or empty), "
        "valid_until (YYYY-MM-DD or empty). Return ONLY JSON."
    )

    parts: list[dict[str, Any]] = [{"text": prompt}]
    if mime_type.startswith("text/") or mime_type == "application/json":
        text_preview = content_bytes.decode("utf-8", errors="ignore")[:8000]
        parts.append({"text": f"Filename: {filename}\nContent:\n{text_preview}"})
    else:
        b64 = base64.b64encode(content_bytes).decode("ascii")
        parts.append({"inline_data": {"mime_type": mime_type or "image/png", "data": b64}})

    try:
        resp = requests.post(
            endpoint,
            json={
                "contents": [{"parts": parts}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
            },
            timeout=12,
        )
        if resp.status_code != 200:
            return None
        payload = resp.json()
        raw_json = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_json)
        return {
            "doc_type": parsed.get("doc_type") or _infer_doc_type("", filename),
            "name": parsed.get("name") or "",
            "father_name": parsed.get("father_name") or "",
            "dob": parsed.get("dob") or "",
            "annual_income": parsed.get("annual_income"),
            "issue_date": parsed.get("issue_date") or "",
            "valid_until": parsed.get("valid_until") or "",
            "extraction_mode": "gemini",
        }
    except Exception:
        return None


def parse_uploaded_document_in_memory(
    filename: str,
    content_bytes: bytes,
    mime_type: str = "text/plain",
    doc_type_hint: str = "",
) -> dict[str, Any]:
    """
    Parse an uploaded document strictly in memory.
    Tries optional Gemini extraction first if configured, then PDF stream extraction
    or Windows WinRT OCR for images, then deterministic regex/JSON parsing.
    """
    gemini_result = _extract_with_gemini(content_bytes, mime_type, filename)
    if gemini_result is not None:
        if doc_type_hint and doc_type_hint != "auto":
            gemini_result["doc_type"] = doc_type_hint
        return {**gemini_result, "filename": filename, "stored_on_disk": False}

    lower_name = filename.lower()
    lower_mime = (mime_type or "").lower()
    mode = "deterministic_fallback"
    decoded = ""

    if lower_mime == "application/pdf" or lower_name.endswith(".pdf") or content_bytes.startswith(b"%PDF"):
        decoded = _extract_text_from_pdf_bytes(content_bytes)
        mode = "pdf_in_memory_parser"
    elif lower_mime.startswith("image/") or lower_name.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff")):
        decoded = _ocr_image_bytes_winrt(content_bytes)
        mode = "windows_winrt_ocr" if decoded else "image_ocr_unavailable"
    else:
        decoded = content_bytes.decode("utf-8", errors="ignore")

    extracted = _deterministic_extract_text(decoded, filename=filename, extraction_mode=mode)
    if doc_type_hint and doc_type_hint != "auto":
        extracted["doc_type"] = doc_type_hint
    return {**extracted, "filename": filename, "stored_on_disk": False}


def _resolve_contact_and_helpline(doc_type: str, issue_kind: str) -> dict[str, str]:
    """Return exact office to contact and verified toll-free helpline (EN + KN) for a mismatch."""
    dt = (doc_type or "").lower()
    if dt == "aadhaar":
        return {
            "contact": "UIDAI Aadhaar Seva Kendra / Nearest Grama One or Bank Aadhaar Desk",
            "contact_kn": "ಹತ್ತಿರದ ಆಧಾರ್ ಸೇವಾ ಕೇಂದ್ರ / ಗ್ರಾಮ ಒನ್ ಕೇಂದ್ರ",
            "helpline": "1947 (UIDAI Toll-Free) · 1902 (Karnataka Citizen Helpline)",
            "helpline_kn": "1947 (ಆಧಾರ್ ಉಚಿತ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ನಾಗರಿಕ ಸಹಾಯವಾಣಿ)",
        }
    if dt == "ration_card":
        return {
            "contact": "Food & Civil Supplies Inspector / Grama One / Bangalore One",
            "contact_kn": "ಆಹಾರ ಮತ್ತು ನಾಗರಿಕ ಸರಬರಾಜು ಇಲಾಖೆ / ಗ್ರಾಮ ಒನ್",
            "helpline": "1967 (Ahara Toll-Free) · 1902 (Karnataka Helpline)",
            "helpline_kn": "1967 (ಆಹಾರ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ)",
        }
    if dt == "labour_card":
        return {
            "contact": "Karnataka Labour Dept / KBOCWWB Facilitation Officer",
            "contact_kn": "ಕರ್ನಾಟಕ ಕಾರ್ಮಿಕ ಇಲಾಖೆ / KBOCWWB ಕಚೇರಿ",
            "helpline": "155214 (Labour Helpline) · 1902 (Karnataka Helpline)",
            "helpline_kn": "155214 (ಕಾರ್ಮಿಕ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ)",
        }
    if dt == "marks_card":
        return {
            "contact": "School Principal / College Scholarship Nodal Officer / University Registrar",
            "contact_kn": "ಶಾಲಾ/ಕಾಲೇಜು ಪ್ರಾಂಶುಪಾಲರು / ವಿದ್ಯಾರ್ಥಿವೇತನ ನೋಡಲ್ ಅಧಿಕಾರಿ",
            "helpline": "1902 (Karnataka Helpline) · 1947 (UIDAI Aadhaar)",
            "helpline_kn": "1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ) · 1947 (ಆಧಾರ್ ಸಹಾಯವಾಣಿ)",
        }
    if dt == "bank_passbook":
        return {
            "contact": "Home Bank Branch Manager / NPCI-DBT Seeding Counter",
            "contact_kn": "ಬ್ಯಾಂಕ್ ಶಾಖಾ ವ್ಯವಸ್ಥಾಪಕರು / NPCI-DBT ಕೌಂಟರ್",
            "helpline": "1902 (Karnataka DBT Desk) · Bank Toll-Free on Passbook",
            "helpline_kn": "1902 (ಕರ್ನಾಟಕ DBT ವಿಭಾಗ) · ಬ್ಯಾಂಕ್ ಪಾಸ್‌ಬುಕ್ ಸಹಾಯವಾಣಿ",
        }
    if dt in ("income_certificate", "caste_certificate", "age_proof") or issue_kind in ("expiry", "income", "missing"):
        return {
            "contact": "Tahsildar / Revenue Inspector at Nadakacheri (Atalji Janasnehi Kendra) or Grama One",
            "contact_kn": "ತಹಶೀಲ್ದಾರ್ / ನಾಡಕಚೇರಿ (ಅಟಲ್‌ಜಿ ಜನಸ್ನೇಹಿ ಕೇಂದ್ರ) ಅಥವಾ ಗ್ರಾಮ ಒನ್",
            "helpline": "1902 (Karnataka Janaspandana) · 155300 (Citizen Call Center)",
            "helpline_kn": "1902 (ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ) · 155300 (ನಾಗರಿಕ ಸೇವಾ ಕೇಂದ್ರ)",
        }
    return {
        "contact": "Nearest Grama One / Karnataka One / Seva Sindhu Facilitation Center",
        "contact_kn": "ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ / ಸೇವಾ ಸಿಂಧು ಕೇಂದ್ರ",
        "helpline": "1902 (Karnataka Citizen Helpline) · 14555 (AB-ArK Health)",
        "helpline_kn": "1902 (ಕರ್ನಾಟಕ ನಾಗರಿಕ ಸಹಾಯವಾಣಿ) · 14555 (ಆರೋಗ್ಯ ಸಹಾಯವಾಣಿ)",
    }


def predict_document_mismatches(
    profile: dict[str, Any],
    documents: list[dict[str, Any]],
    required_docs: list[str] | None = None,
    target_schemes: list[dict[str, Any]] | None = None,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """
    Analyze extracted document records against the citizen profile and target schemes.
    Returns readiness_score (0-100), risk_level, discrepancies, and fix_checklist.
    """
    today = reference_date or date.today()
    required_docs = required_docs or []
    target_schemes = target_schemes or []

    discrepancies: list[dict[str, Any]] = []
    fix_checklist: list[dict[str, Any]] = []
    score = 100

    profile_name = str(profile.get("full_name", "")).strip()
    profile_father = str(profile.get("father_name", "")).strip()
    profile_age = profile.get("age")
    profile_income = profile.get("annual_income")

    uploaded_types = {str(d.get("doc_type", "")).strip().lower() for d in documents if d.get("doc_type")}

    # 1. Missing required documents check
    missing_docs = [doc for doc in required_docs if doc not in uploaded_types]
    if missing_docs:
        score -= min(35, 10 * len(missing_docs))
        missing_labels_en = [DOC_LABELS.get(d, {}).get("en", d) for d in missing_docs]
        missing_labels_kn = [DOC_LABELS.get(d, {}).get("kn", d) for d in missing_docs]
        discrepancies.append({
            "severity": "critical",
            "code": "MISSING_REQUIRED_DOCS",
            "field": "documents",
            "title": f"Missing {len(missing_docs)} required document(s)",
            "title_kn": f"{len(missing_docs)} ಅಗತ್ಯ ದಾಖಲೆ(ಗಳು) ಲಭ್ಯವಿಲ್ಲ",
            "detail": f"Missing for your optimal schemes: {', '.join(missing_labels_en)}.",
            "detail_kn": f"ಆಯ್ದ ಯೋಜನೆಗಳಿಗೆ ಬೇಕಾದ ದಾಖಲೆಗಳು ಲಭ್ಯವಿಲ್ಲ: {', '.join(missing_labels_kn)}.",
            "docs_involved": missing_docs,
            "similarity_score": None,
            "contact": "Nadakacheri / Grama One / Karnataka One Center",
            "contact_kn": "ನಾಡಕಚೇರಿ / ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ ಕೇಂದ್ರ",
            "helpline": "1902 (Karnataka Helpline) · 1947 (Aadhaar)",
        })
        for doc in missing_docs:
            lbl = DOC_LABELS.get(doc, {})
            ch = _resolve_contact_and_helpline(doc, "missing")
            fix_checklist.append({
                "id": f"missing_{doc}",
                "priority": "high",
                "action": f"Obtain/upload {lbl.get('en', doc)} before submitting application.",
                "action_kn": f"ಅರ್ಜಿ ಸಲ್ಲಿಸುವ ಮೊದಲು {lbl.get('kn', doc)} ಪಡೆಯಿರಿ/ಅಪ್‌ಲೋಡ್ ಮಾಡಿ.",
                "where_to_fix": ch["contact"],
                "helpline": ch["helpline"],
            })

    # 2. Name spelling fuzzy checks (against profile name & pairwise across docs)
    named_docs = [d for d in documents if str(d.get("name", "")).strip()]
    anchor_name = profile_name or (str(named_docs[0]["name"]).strip() if named_docs else "")

    if anchor_name:
        for doc in named_docs:
            doc_name = str(doc.get("name", "")).strip()
            doc_type = str(doc.get("doc_type", "document"))
            doc_label = DOC_LABELS.get(doc_type, {}).get("en", doc_type)
            doc_label_kn = DOC_LABELS.get(doc_type, {}).get("kn", doc_type)
            sim = fuzzy_name_similarity(anchor_name, doc_name)

            if sim < 75.0:
                score -= 22
                ch = _resolve_contact_and_helpline(doc_type, "name")
                discrepancies.append({
                    "severity": "critical",
                    "code": "NAME_SEVERE_MISMATCH",
                    "field": "name",
                    "title": f"Severe name mismatch on {doc_label} ({sim}% match)",
                    "title_kn": f"{doc_label_kn} ನಲ್ಲಿ ಹೆಸರಿನಲ್ಲಿ ಗಂಭೀರ ವ್ಯತ್ಯಾಸ ({sim}% ಹೊಂದಾಣಿಕೆ)",
                    "detail": f"Profile/Aadhaar has '{anchor_name}', but {doc_label} shows '{doc_name}'. High risk of DBT rejection.",
                    "detail_kn": f"ಪ್ರೊಫೈಲ್‌ನಲ್ಲಿ '{anchor_name}' ಇದೆ, ಆದರೆ {doc_label_kn} ನಲ್ಲಿ '{doc_name}' ಇದೆ.",
                    "docs_involved": [doc_type],
                    "similarity_score": sim,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })
                fix_checklist.append({
                    "id": f"fix_name_{doc_type}",
                    "priority": "high",
                    "action": f"Correct name on {doc_label} from '{doc_name}' to '{anchor_name}'.",
                    "action_kn": f"{doc_label_kn} ನಲ್ಲಿ ಹೆಸರನ್ನು '{doc_name}' ನಿಂದ '{anchor_name}' ಗೆ ಸರಿಪಡಿಸಿ.",
                    "where_to_fix": ch["contact"],
                    "helpline": ch["helpline"],
                })
            elif sim < 98.0:
                score -= 10
                ch = _resolve_contact_and_helpline(doc_type, "name")
                discrepancies.append({
                    "severity": "warning",
                    "code": "NAME_SPELLING_VARIATION",
                    "field": "name",
                    "title": f"Minor name spelling/initial variation on {doc_label} ({sim}% match)",
                    "title_kn": f"{doc_label_kn} ನಲ್ಲಿ ಹೆಸರಿನ ಅಕ್ಷರ/ಇನಿಷಿಯಲ್ ವ್ಯತ್ಯಾಸ ({sim}% ಹೊಂದಾಣಿಕೆ)",
                    "detail": f"'{anchor_name}' vs '{doc_name}'. Initials or spelling differences often trigger automated e-KYC holds.",
                    "detail_kn": f"'{anchor_name}' ಮತ್ತು '{doc_name}' ನಡುವಿನ ವ್ಯತ್ಯಾಸವು e-KYC ತಡೆಗೆ ಕಾರಣವಾಗಬಹುದು.",
                    "docs_involved": [doc_type],
                    "similarity_score": sim,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })
                fix_checklist.append({
                    "id": f"warn_name_{doc_type}",
                    "priority": "medium",
                    "action": f"Standardize initials/spelling on {doc_label} ('{doc_name}') to match '{anchor_name}' or attach Gazetted affidavit.",
                    "action_kn": f"{doc_label_kn} ನಲ್ಲಿ '{doc_name}' ಹೆಸರನ್ನು '{anchor_name}' ಗೆ ಸಮಾನಗೊಳಿಸಿ.",
                    "where_to_fix": ch["contact"],
                    "helpline": ch["helpline"],
                })

    # 2b. Father's Name consistency checks (against profile & across docs)
    father_docs = [d for d in documents if str(d.get("father_name", "")).strip()]
    anchor_father = profile_father or (str(father_docs[0]["father_name"]).strip() if father_docs else "")

    if anchor_father:
        for doc in father_docs:
            doc_father = str(doc.get("father_name", "")).strip()
            doc_type = str(doc.get("doc_type", "document"))
            doc_label = DOC_LABELS.get(doc_type, {}).get("en", doc_type)
            doc_label_kn = DOC_LABELS.get(doc_type, {}).get("kn", doc_type)
            sim = fuzzy_name_similarity(anchor_father, doc_father)

            if sim < 75.0:
                score -= 20
                ch = _resolve_contact_and_helpline(doc_type, "father_name")
                discrepancies.append({
                    "severity": "critical",
                    "code": "FATHER_NAME_SEVERE_MISMATCH",
                    "field": "father_name",
                    "title": f"Father's name mismatch on {doc_label} ({sim}% match)",
                    "title_kn": f"{doc_label_kn} ನಲ್ಲಿ ತಂದೆಯ ಹೆಸರಿನಲ್ಲಿ ಗಂಭೀರ ವ್ಯತ್ಯಾಸ ({sim}% ಹೊಂದಾಣಿಕೆ)",
                    "detail": f"Expected '{anchor_father}', but {doc_label} shows '{doc_father}'.",
                    "detail_kn": f"ನಿರೀಕ್ಷಿತ ತಂದೆಯ ಹೆಸರು '{anchor_father}', ಆದರೆ {doc_label_kn} ನಲ್ಲಿ '{doc_father}' ಇದೆ.",
                    "docs_involved": [doc_type],
                    "similarity_score": sim,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })
                fix_checklist.append({
                    "id": f"fix_father_{doc_type}",
                    "priority": "high",
                    "action": f"Correct father's name on {doc_label} from '{doc_father}' to '{anchor_father}'.",
                    "action_kn": f"{doc_label_kn} ನಲ್ಲಿ ತಂದೆಯ ಹೆಸರನ್ನು '{doc_father}' ನಿಂದ '{anchor_father}' ಗೆ ಸರಿಪಡಿಸಿ.",
                    "where_to_fix": ch["contact"],
                    "helpline": ch["helpline"],
                })
            elif sim < 98.0:
                score -= 10
                ch = _resolve_contact_and_helpline(doc_type, "father_name")
                discrepancies.append({
                    "severity": "warning",
                    "code": "FATHER_NAME_SPELLING_VARIATION",
                    "field": "father_name",
                    "title": f"Father's name spelling/initial variation on {doc_label} ({sim}% match)",
                    "title_kn": f"{doc_label_kn} ನಲ್ಲಿ ತಂದೆಯ ಹೆಸರಿನ ಅಕ್ಷರ ವ್ಯತ್ಯಾಸ ({sim}% ಹೊಂದಾಣಿಕೆ)",
                    "detail": f"'{anchor_father}' vs '{doc_father}'. Initials or spelling must match across documents.",
                    "detail_kn": f"'{anchor_father}' ಮತ್ತು '{doc_father}' ನಡುವಿನ ವ್ಯತ್ಯಾಸವನ್ನು ಸರಿಪಡಿಸಿ.",
                    "docs_involved": [doc_type],
                    "similarity_score": sim,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })
                fix_checklist.append({
                    "id": f"warn_father_{doc_type}",
                    "priority": "medium",
                    "action": f"Match father's name on {doc_label} ('{doc_father}') with '{anchor_father}'.",
                    "action_kn": f"{doc_label_kn} ನಲ್ಲಿ ತಂದೆಯ ಹೆಸರನ್ನು '{anchor_father}' ಗೆ ಹೊಂದಿಸಿ.",
                    "where_to_fix": ch["contact"],
                    "helpline": ch["helpline"],
                })

    # 3. DOB / Age consistency across documents
    parsed_dobs: list[tuple[str, date]] = []
    for doc in documents:
        d = _parse_date(doc.get("dob"))
        if d:
            parsed_dobs.append((str(doc.get("doc_type", "document")), d))
            if profile_age is not None:
                approx_age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
                if abs(approx_age - int(profile_age)) > 1:
                    doc_type_k = str(doc.get("doc_type", "document"))
                    doc_label = DOC_LABELS.get(doc_type_k, {}).get("en", doc_type_k)
                    ch = _resolve_contact_and_helpline(doc_type_k, "dob")
                    score -= 12
                    discrepancies.append({
                        "severity": "warning",
                        "code": "AGE_DOB_MISMATCH",
                        "field": "dob",
                        "title": f"Age on {doc_label} ({approx_age} yrs) differs from profile age ({profile_age} yrs)",
                        "title_kn": f"{doc_label} ನಲ್ಲಿರುವ ವಯಸ್ಸು ({approx_age}) ಪ್ರೊಫೈಲ್ ವಯಸ್ಸಿಗೆ ({profile_age}) ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ",
                        "detail": f"DOB {d.isoformat()} implies age {approx_age}, whereas intake profile entered {profile_age}.",
                        "detail_kn": f"ಜನ್ಮ ದಿನಾಂಕ {d.isoformat()} ಪ್ರಕಾರ ವಯಸ್ಸು {approx_age} ಆಗಿದೆ.",
                        "docs_involved": [doc_type_k],
                        "similarity_score": None,
                        "contact": ch["contact"],
                        "contact_kn": ch["contact_kn"],
                        "helpline": ch["helpline"],
                    })

    unique_dobs = {d for _, d in parsed_dobs}
    if len(unique_dobs) > 1:
        score -= 15
        docs_list = [dt for dt, _ in parsed_dobs]
        discrepancies.append({
            "severity": "critical",
            "code": "DOB_CONFLICT_ACROSS_DOCS",
            "field": "dob",
            "title": "Date of birth conflicts across uploaded documents",
            "title_kn": "ದಾಖಲೆಗಳ ನಡುವೆ ಜನ್ಮ ದಿನಾಂಕದಲ್ಲಿ ವ್ಯತ್ಯಾಸವಿದೆ",
            "detail": f"Multiple DOB values detected: {', '.join(sorted(x.isoformat() for x in unique_dobs))}.",
            "detail_kn": f"ಬೇರೆ ಬೇರೆ ಜನ್ಮ ದಿನಾಂಕಗಳು ಕಂಡುಬಂದಿವೆ: {', '.join(sorted(x.isoformat() for x in unique_dobs))}.",
            "docs_involved": docs_list,
            "similarity_score": None,
            "contact": "UIDAI Aadhaar Seva Kendra / School Principal / Tahsildar Office",
            "contact_kn": "ಆಧಾರ್ ಸೇವಾ ಕೇಂದ್ರ / ಶಾಲಾ ಪ್ರಾಂಶುಪಾಲರು / ತಹಶೀಲ್ದಾರ್ ಕಚೇರಿ",
            "helpline": "1947 (UIDAI) · 1902 (Karnataka Citizen Helpline)",
        })
        fix_checklist.append({
            "id": "fix_dob_conflict",
            "priority": "high",
            "action": "Align Date of Birth across Aadhaar and school/age certificates before verification.",
            "action_kn": "ಆಧಾರ್ ಮತ್ತು ವಯಸ್ಸಿನ ಪ್ರಮಾಣಪತ್ರದಲ್ಲಿ ಜನ್ಮ ದಿನಾಂಕವನ್ನು ಒಂದೇ ರೀತಿ ಸರಿಪಡಿಸಿ.",
            "where_to_fix": "UIDAI Seva Kendra / School / Tahsildar Office",
            "helpline": "1947 (UIDAI) · 1902 (Karnataka Helpline)",
        })

    # 4. Certificate Expiry check
    for doc in documents:
        doc_type = str(doc.get("doc_type", "document"))
        doc_label = DOC_LABELS.get(doc_type, {}).get("en", doc_type)
        doc_label_kn = DOC_LABELS.get(doc_type, {}).get("kn", doc_type)
        valid_until = _parse_date(doc.get("valid_until"))
        if valid_until:
            ch = _resolve_contact_and_helpline(doc_type, "expiry")
            if valid_until < today:
                days_expired = (today - valid_until).days
                score -= 22
                discrepancies.append({
                    "severity": "critical",
                    "code": "CERTIFICATE_EXPIRED",
                    "field": "valid_until",
                    "title": f"{doc_label} expired {days_expired} day(s) ago",
                    "title_kn": f"{doc_label_kn} ಅವಧಿ {days_expired} ದಿನಗಳ ಹಿಂದೆ ಮುಗಿದಿದೆ",
                    "detail": f"Valid until was {valid_until.isoformat()}. Expired certificates trigger automatic rejection.",
                    "detail_kn": f"ಮಾನ್ಯತಾ ಅವಧಿ {valid_until.isoformat()} ರಂದು ಕೊನೆಗೊಂಡಿದೆ.",
                    "docs_involved": [doc_type],
                    "similarity_score": None,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })
                fix_checklist.append({
                    "id": f"renew_{doc_type}",
                    "priority": "high",
                    "action": f"Renew expired {doc_label} (expired {valid_until.isoformat()}).",
                    "action_kn": f"ಅವಧಿ ಮುಗಿದ {doc_label_kn} ಅನ್ನು ನವೀಕರಿಸಿ.",
                    "where_to_fix": ch["contact"],
                    "helpline": ch["helpline"],
                })
            elif (valid_until - today).days <= 30:
                days_left = (valid_until - today).days
                score -= 5
                discrepancies.append({
                    "severity": "warning",
                    "code": "CERTIFICATE_EXPIRING_SOON",
                    "field": "valid_until",
                    "title": f"{doc_label} expires in {days_left} day(s)",
                    "title_kn": f"{doc_label_kn} ಇನ್ನು {days_left} ದಿನಗಳಲ್ಲಿ ಅವಧಿ ಮುಗಿಯಲಿದೆ",
                    "detail": f"Valid until {valid_until.isoformat()}. Renew early if verification takes 3–4 weeks.",
                    "detail_kn": f"ಮಾನ್ಯತಾ ಅವಧಿ {valid_until.isoformat()} ರಂದು ಮುಗಿಯಲಿದೆ.",
                    "docs_involved": [doc_type],
                    "similarity_score": None,
                    "contact": ch["contact"],
                    "contact_kn": ch["contact_kn"],
                    "helpline": ch["helpline"],
                })

    # 5. Certified income vs scheme limits & declared income
    for doc in documents:
        cert_income = doc.get("annual_income")
        if cert_income is None or cert_income == "":
            continue
        cert_income_val = float(cert_income)
        doc_type = str(doc.get("doc_type", "income_certificate"))
        doc_label = DOC_LABELS.get(doc_type, {}).get("en", doc_type)
        ch = _resolve_contact_and_helpline(doc_type, "income")

        if profile_income is not None and abs(cert_income_val - float(profile_income)) > 10000:
            score -= 8
            discrepancies.append({
                "severity": "warning",
                "code": "INCOME_PROFILE_DRIFT",
                "field": "annual_income",
                "title": f"Income on {doc_label} (₹{int(cert_income_val):,}) differs from intake form (₹{int(float(profile_income)):,})",
                "title_kn": f"{doc_label} ಆದಾಯ (₹{int(cert_income_val):,}) ಅರ್ಜಿ ಆದಾಯಕ್ಕಿಂತ (₹{int(float(profile_income)):,}) ಭಿನ್ನವಾಗಿದೆ",
                "detail": "Ensure declared annual income matches your official Tahsildar certificate.",
                "detail_kn": "ನಮೂದಿಸಿದ ಆದಾಯವು ಅಧಿಕೃತ ಆದಾಯ ಪ್ರಮಾಣಪತ್ರಕ್ಕೆ ಹೊಂದಿಕೆಯಾಗಬೇಕು.",
                "docs_involved": [doc_type],
                "similarity_score": None,
                "contact": ch["contact"],
                "contact_kn": ch["contact_kn"],
                "helpline": ch["helpline"],
            })

        exceeded_schemes = [
            s["name"]
            for s in target_schemes
            if s.get("max_income") is not None and cert_income_val > float(s["max_income"])
        ]
        if exceeded_schemes:
            score -= 20
            discrepancies.append({
                "severity": "critical",
                "code": "INCOME_EXCEEDS_SCHEME_LIMIT",
                "field": "annual_income",
                "title": f"Certified income ₹{int(cert_income_val):,} exceeds limit for {len(exceeded_schemes)} scheme(s)",
                "title_kn": f"ಪ್ರಮಾಣೀಕೃತ ಆದಾಯ ₹{int(cert_income_val):,} {len(exceeded_schemes)} ಯೋಜನೆಗಳ ಮಿತಿಯನ್ನು ಮೀರಿದೆ",
                "detail": f"Exceeds max income ceiling for: {', '.join(exceeded_schemes)}.",
                "detail_kn": f"ಈ ಯೋಜನೆಗಳ ಆದಾಯ ಮಿತಿಗಿಂತ ಹೆಚ್ಚಿದೆ: {', '.join(exceeded_schemes)}.",
                "docs_involved": [doc_type],
                "similarity_score": None,
                "contact": ch["contact"],
                "contact_kn": ch["contact_kn"],
                "helpline": ch["helpline"],
            })
            fix_checklist.append({
                "id": "income_limit_check",
                "priority": "high",
                "action": f"Re-check eligibility with ₹{int(cert_income_val):,} certified income or update income certificate if household income changed.",
                "action_kn": f"₹{int(cert_income_val):,} ಆದಾಯದೊಂದಿಗೆ ಅರ್ಹತೆ ಮರುಪರಿಶೀಲಿಸಿ ಅಥವಾ ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ ನವೀಕರಿಸಿ.",
                "where_to_fix": ch["contact"],
                "helpline": ch["helpline"],
            })

    score = max(0, min(100, int(round(score))))
    all_verified = len(documents) > 0 and len(discrepancies) == 0 and score == 100
    if all_verified:
        risk_level = "READY"
        verdict_title = "ALL DOCUMENTS VERIFIED — SAFE TO APPLY ON OFFICIAL PORTAL"
        verdict_title_kn = "ಎಲ್ಲಾ ದಾಖಲೆಗಳು ಸರಿಯಾಗಿವೆ — ಅಧಿಕೃತ ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಅರ್ಜಿ ಸಲ್ಲಿಸಬಹುದು"
    elif score >= 85 and not any(d["severity"] == "critical" for d in discrepancies):
        risk_level = "READY"
        verdict_title = "MOSTLY READY — REVIEW MINOR WARNINGS BEFORE APPLYING"
        verdict_title_kn = "ಬಹುತೇಕ ಸಿದ್ಧವಾಗಿದೆ — ಸಣ್ಣ ಎಚ್ಚರಿಕೆಗಳನ್ನು ಪರಿಶೀಲಿಸಿ"
    elif score >= 55:
        risk_level = "NEEDS_FIXES"
        verdict_title = "FIX DOCUMENT MISMATCHES BEFORE APPLYING"
        verdict_title_kn = "ಅರ್ಜಿ ಸಲ್ಲಿಸುವ ಮೊದಲು ದಾಖಲೆ ವ್ಯತ್ಯಾಸಗಳನ್ನು ಸರಿಪಡಿಸಿ"
    else:
        risk_level = "HIGH_REJECTION_RISK"
        verdict_title = "HIGH REJECTION RISK — DO NOT APPLY UNTIL FIXED"
        verdict_title_kn = "ತಿರಸ್ಕೃತ ಅಪಾಯ ಹೆಚ್ಚು — ಸರಿಪಡಿಸುವವರೆಗೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಬೇಡಿ"

    if not fix_checklist:
        fix_checklist.append({
            "id": "ready_to_submit",
            "priority": "low",
            "action": "All verified documents align! Keep original documents ready for Grama One / Seva Sindhu upload.",
            "action_kn": "ಎಲ್ಲಾ ದಾಖಲೆಗಳು ಸರಿಯಾಗಿವೆ! ಗ್ರಾಮ ಒನ್ / ಸೇವಾ ಸಿಂಧು ಅಪ್‌ಲೋಡ್‌ಗೆ ಮೂಲ ದಾಖಲೆಗಳನ್ನು ಸಿದ್ಧವಾಗಿಡಿ.",
            "where_to_fix": "Seva Sindhu / Grama One",
        })

    return {
        "all_verified": all_verified,
        "verdict_title": verdict_title,
        "verdict_title_kn": verdict_title_kn,
        "readiness_score": score,
        "risk_level": risk_level,
        "discrepancy_count": len(discrepancies),
        "discrepancies": discrepancies,
        "fix_checklist": fix_checklist,
        "documents_checked": len(documents),
        "missing_required_docs": missing_docs,
        "fuzzy_engine": "rapidfuzz" if HAS_RAPIDFUZZ else "difflib_fallback",
        "privacy_notice": "Processed strictly in memory. Zero document images, PDFs, or PII stored on disk.",
    }


def get_demo_presets() -> dict[str, Any]:
    """Provide 1-click Clean and Mismatch synthetic demo profiles for reliable live demos."""
    today = date.today()
    valid_future = date(today.year + 2, 12, 31).isoformat()
    expired_past = date(today.year - 1, 3, 15).isoformat()

    return {
        "clean": {
            "label": "Sample Clean Profile (Ramesh Kumar — Student)",
            "label_kn": "ಸ್ವಚ್ಛ ಮಾದರಿ ಪ್ರೊಫೈಲ್ (ರಮೇಶ್ ಕುಮಾರ್ — ವಿದ್ಯಾರ್ಥಿ)",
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
                    "annual_income": None,
                    "issue_date": "2020-01-10",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "income_certificate",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "",
                    "annual_income": 140000,
                    "issue_date": f"{today.year}-01-15",
                    "valid_until": valid_future,
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "caste_certificate",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "",
                    "annual_income": None,
                    "issue_date": "2022-06-20",
                    "valid_until": valid_future,
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "marks_card",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "2006-05-14",
                    "annual_income": None,
                    "issue_date": f"{today.year}-05-20",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "bank_passbook",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "",
                    "annual_income": None,
                    "issue_date": "2023-08-01",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "ration_card",
                    "name": "Ramesh Kumar",
                    "father_name": "Suresh Gowda",
                    "dob": "",
                    "annual_income": 140000,
                    "issue_date": "2021-04-12",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
            ],
        },
        "mismatch": {
            "label": "Sample Mismatch Profile (Spelling + Father Name + Expired Cert + Income)",
            "label_kn": "ದೋಷಯುಕ್ತ ಮಾದರಿ ಪ್ರೊಫೈಲ್ (ಹೆಸರು/ತಂದೆ ಹೆಸರು ವ್ಯತ್ಯಾಸ + ಅವಧಿ ಮೀರಿದ ಪ್ರಮಾಣಪತ್ರ)",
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
                    "annual_income": None,
                    "issue_date": "2020-01-10",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "income_certificate",
                    "name": "Ramesh K",
                    "father_name": "Suresh G",
                    "dob": "",
                    "annual_income": 285000,
                    "issue_date": "2020-03-15",
                    "valid_until": expired_past,
                    "extraction_mode": "synthetic_preset",
                },
                {
                    "doc_type": "marks_card",
                    "name": "Suresh M",
                    "father_name": "Venkatesh Rao",
                    "dob": "2003-11-02",
                    "annual_income": None,
                    "issue_date": f"{today.year}-05-20",
                    "valid_until": "",
                    "extraction_mode": "synthetic_preset",
                },
            ],
        },
    }
