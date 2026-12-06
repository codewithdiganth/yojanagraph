"""
OCR Extraction Engine for YojanaGraph using pytesseract (eng+kan) and pdf2image.

Extracts up to 8 fields strictly where present via regex & keyword rules:
- name
- father_name
- dob
- income_amount
- issue_date
- expiry_date
- certificate_type
- category

Never guesses missing values (leaves them empty).
Discards Aadhaar-like numbers, bank account numbers, OTPs, and passwords.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
from statistics import mean
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

try:
    import pytesseract
    from pytesseract import Output as TesseractOutput
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore
    TesseractOutput = None  # type: ignore

try:
    from pdf2image import convert_from_path
except ImportError:  # pragma: no cover
    convert_from_path = None  # type: ignore


OCR_FIELDS: tuple[str, ...] = (
    "name",
    "father_name",
    "dob",
    "income_amount",
    "issue_date",
    "expiry_date",
    "certificate_type",
    "category",
)

# Sensitive patterns that must NEVER be stored or returned in extracted values
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b|\b\d{12}\b")
_BANK_ACCT_RE = re.compile(
    r"(?:bank\s*(?:account|a/c|acct)|account\s*no|a/c\s*no|acct\s*no)\s*[:=-]?\s*\d{6,18}",
    re.IGNORECASE,
)
_OTP_PASS_RE = re.compile(
    r"(?:otp|one\s*time\s*password|password|pin)\s*[:=-]?\s*[A-Za-z0-9@#$_*!-]{3,20}",
    re.IGNORECASE,
)


def _configure_tesseract_binary() -> str:
    """Locate tesseract executable across Homebrew/macOS/Linux default paths."""
    candidates = [
        os.getenv("TESSERACT_CMD", "").strip(),
        shutil.which("tesseract") or "",
        "/opt/homebrew/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/usr/bin/tesseract",
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            if pytesseract is not None:
                pytesseract.pytesseract.tesseract_cmd = cand
            return cand
    return ""


def _resolve_poppler_path() -> str | None:
    """Locate poppler binaries directory (pdftoppm) for pdf2image."""
    env_dir = os.getenv("POPPLER_PATH", "").strip()
    if env_dir and Path(env_dir).exists():
        return env_dir
    which_pdftoppm = shutil.which("pdftoppm")
    if which_pdftoppm:
        return str(Path(which_pdftoppm).parent)
    for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        if (Path(d) / "pdftoppm").exists():
            return d
    return None


def _resolve_ocr_languages() -> str:
    """Prefer eng+kan; verify installed languages if tesseract is available."""
    if pytesseract is None or not _configure_tesseract_binary():
        return "eng+kan"
    try:
        langs = set(pytesseract.get_languages(config=""))
        if "eng" in langs and "kan" in langs:
            return "eng+kan"
        if "eng" in langs:
            return "eng"
    except Exception:
        pass
    return "eng+kan"


def measure_image_sharpness(img: Image.Image) -> float:
    """
    Compute Laplacian-like edge variance on grayscale image.
    Sharp text documents typically score > 120; heavily blurred photos score < 40.
    """
    gray = img.convert("L")
    if max(gray.size) > 1600:
        gray.thumbnail((1600, 1600))
    edges = gray.filter(ImageFilter.FIND_EDGES)
    arr = np.asarray(edges, dtype=np.float32)
    return float(round(float(np.var(arr)), 2))


def _preprocess_for_ocr(img: Image.Image) -> Image.Image:
    """Convert image cleanly to high-contrast RGB/grayscale for Tesseract."""
    rgb = img.convert("RGB")
    if rgb.width < 1100:
        scale = min(2.5, 1200 / max(1, rgb.width))
        rgb = rgb.resize((int(rgb.width * scale), int(rgb.height * scale)), Image.Resampling.BICUBIC)
    gray = ImageOps.grayscale(rgb)
    return ImageOps.autocontrast(gray, cutoff=1)


def _ocr_pil_image(img: Image.Image, languages: str) -> tuple[str, list[tuple[str, float]]]:
    """Run pytesseract.image_to_data and return (text, [(word, conf), ...])."""
    if pytesseract is None:
        raise RuntimeError("pytesseract is not installed.")
    _configure_tesseract_binary()
    processed = _preprocess_for_ocr(img)
    data = pytesseract.image_to_data(
        processed,
        lang=languages,
        output_type=TesseractOutput.DICT,
    )
    words: list[str] = []
    word_confs: list[tuple[str, float]] = []

    # Reconstruct lines carefully so key:value layout stays intact
    lines_map: dict[tuple[int, int, int], list[str]] = {}
    n = len(data.get("text", []))
    for i in range(n):
        txt = str(data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not txt or conf < 0:
            continue
        key = (
            int(data["block_num"][i]),
            int(data["par_num"][i]),
            int(data["line_num"][i]),
        )
        lines_map.setdefault(key, []).append(txt)
        words.append(txt)
        word_confs.append((txt, conf))

    lines = [" ".join(tokens) for _, tokens in sorted(lines_map.items())]
    raw_text = "\n".join(lines).strip()
    if not raw_text:
        raw_text = pytesseract.image_to_string(processed, lang=languages).strip()
    return raw_text, word_confs


def discard_sensitive_numbers(text: str) -> tuple[str, bool]:
    """
    Remove Aadhaar-like 12-digit numbers, bank account numbers, OTPs, and passwords
    from OCR text before extraction or storage. Returns (cleaned_text, aadhaar_detected).
    """
    if not text:
        return "", False
    aadhaar_found = bool(_AADHAAR_RE.search(text))
    cleaned = _AADHAAR_RE.sub("", text)
    cleaned = _BANK_ACCT_RE.sub("", cleaned)
    cleaned = _OTP_PASS_RE.sub("", cleaned)
    return cleaned, aadhaar_found


def _infer_certificate_type(text: str, filename: str = "") -> tuple[str, bool]:
    """Infer certificate_type only when explicit keywords appear; else return ''."""
    combined = f"{filename} {text}".lower()
    mapping = [
        ("income_certificate", ["income certificate", "annual income", "tahsildar", "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ", "ಆದಾಯ"]),
        ("caste_certificate", ["caste certificate", "ಜಾತಿ ಪ್ರಮಾಣಪತ್ರ", "ಜಾತಿ"]),
        ("residence_certificate", ["residence certificate", "domicile certificate", "residential certificate", "ನಿವಾಸ ಪ್ರಮಾಣಪತ್ರ"]),
        ("marks_card", ["marks card", "marksheet", "sslc", "puc", "statement of marks", "ಅಂಕಪಟ್ಟಿ"]),
        ("ration_card", ["ration card", "antyodaya", "ಪಡಿತರ ಚೀಟಿ", "ರೇಷನ್ ಕಾರ್ಡ್"]),
        ("labour_card", ["labour card", "kbocwwb", "construction worker", "ಕಾರ್ಮಿಕ ಕಾರ್ಡ್"]),
        ("bank_passbook", ["passbook", "ifsc", "ಬ್ಯಾಂಕ್ ಪಾಸ್"]),
        ("age_proof", ["birth certificate", "age proof", "ಜನನ ಪ್ರಮಾಣಪತ್ರ"]),
        ("pan", ["pan card", "permanent account number", "income tax department", "ಪ್ಯಾನ್"]),
        ("aadhaar", ["aadhaar", "aadhar", "uidai", "ಆಧಾರ್"]),
    ]
    for ctype, keywords in mapping:
        if any(kw in combined for kw in keywords):
            # Explicit match if keyword appeared in OCR text itself
            in_text = any(kw in text.lower() for kw in keywords)
            return ctype, in_text
    return "", False


def _token_confidence_for_value(
    value: str,
    word_confs: list[tuple[str, float]],
    base_conf: float,
    is_blurry: bool,
    labeled_match: bool,
) -> float:
    """Compute realistic field confidence (0..100) from matched OCR word confidences."""
    if not value:
        return 0.0
    tokens = [t.lower() for t in re.findall(r"[\w\u0c80-\u0cff]+", value) if len(t) >= 2]
    matched_scores: list[float] = []
    if word_confs and tokens:
        for tok in tokens:
            for w, c in word_confs:
                w_low = w.lower()
                if tok in w_low or w_low in tok:
                    matched_scores.append(c)
                    break
    score = mean(matched_scores) if matched_scores else base_conf
    if not labeled_match:
        score = min(score, 72.0)
    if is_blurry:
        score = min(score, 52.0)
    return float(round(max(0.0, min(100.0, score)), 1))


def _confidence_level(score: float, has_value: bool) -> str:
    if not has_value:
        return "missing"
    if score >= 80.0:
        return "high"
    if score >= 65.0:
        return "medium"
    return "low"


def extract_fields_from_ocr_text(
    raw_text: str,
    word_confidences: list[tuple[str, float]] | None = None,
    is_blurry: bool = False,
    filename: str = "",
) -> dict[str, Any]:
    """
    Extract the 8 structured fields from OCR text using regex & keyword rules.
    Never guesses missing fields (leaves empty string '').
    Discards Aadhaar-like numbers, bank account numbers, OTPs, and passwords.
    """
    cleaned_text, aadhaar_discarded = discard_sensitive_numbers(raw_text)
    has_word_confs = word_confidences is not None
    word_confs = word_confidences or []
    if word_confs:
        base_conf = float(round(mean(c for _, c in word_confs), 1))
    elif has_word_confs:
        base_conf = 0.0
    else:
        base_conf = 45.0 if is_blurry else 82.0

    stop_labels = (
        r"(?=\s+(?:father(?:'s)?\s*name|guardian\s*name|dob|date\s*of\s*birth|"
        r"annual\s*income|family\s*income|income|valid\s*until|valid\s*upto|"
        r"valid\s*till|expiry\s*date|issue\s*date|issued\s*on|certificate\s*type|"
        r"doc(?:ument)?\s*type|category|caste\s*category|ತಂದೆಯ\s*ಹೆಸರು|ಜನ್ಮ\s*ದಿನಾಂಕ|"
        r"ವಾರ್ಷಿಕ\s*ಆದಾಯ|ನೀಡಿದ\s*ದಿನಾಂಕ|ಮಾನ್ಯತಾ\s*ಅವಧಿ|ವರ್ಗ)\s*[:=-]|$)"
    )

    def _find_labeled(patterns: list[str]) -> tuple[str, bool]:
        for pat in patterns:
            m = re.search(pat, cleaned_text, re.IGNORECASE | re.MULTILINE)
            if m:
                val = re.split(stop_labels, m.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
                val = re.sub(r"\s+", " ", val).strip(" :,-.|")
                # Never allow stray 12-digit numbers to survive in any extracted field
                if val and not _AADHAAR_RE.search(val):
                    return val, True
        return "", False

    name_val, name_lbl = _find_labeled([
        r"(?:full\s*name|applicant\s*name|candidate\s*name|student\s*name|name\s*of\s*candidate|name|ಅರ್ಜಿದಾರರ\s*ಹೆಸರು|ಪೂರ್ಣ\s*ಹೆಸರು|ಹೆಸರು)\s*[:=-]\s*([^\r\n,;]+)",
        r"certify\s+that\s+(?:sri|smt|kum|mr|ms|shri)?\.?\s*([A-Za-z][A-Za-z\s.]{2,40}?)(?:\s+(?:s/o|d/o|w/o|son\s+of|daughter\s+of)|,|\r|\n)",
    ])

    father_val, father_lbl = _find_labeled([
        r"(?:father(?:'s)?\s*name|guardian(?:'s)?\s*name|father|ತಂದೆಯ\s*ಹೆಸರು|ಪೋಷಕರ\s*ಹೆಸರು|ತಂದೆ)\s*[:=-]\s*([^\r\n,;]+)",
        r"(?:\b[SDWC]/[Oo]\b|son\s+of|daughter\s+of|wife\s+of)\s*[:=-]?\s*([A-Za-z][A-Za-z\s.]{2,40}?)(?:,|\r|\n|$)",
    ])

    dob_val, dob_lbl = _find_labeled([
        r"(?:dob|date\s*of\s*birth|birth\s*date|d\.o\.b|ಜನ್ಮ\s*ದಿನಾಂಕ|ಹುಟ್ಟಿದ\s*ದಿನಾಂಕ)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])

    income_raw, income_lbl = _find_labeled([
        r"(?:annual\s*income|total\s*annual\s*income|family\s*income|income|ವಾರ್ಷಿಕ\s*ಆದಾಯ|ಕುಟುಂಬದ\s*ಆದಾಯ|ಆದಾಯ)\s*[:=-]?\s*(?:rs\.?|inr|₹|ರೂ\.?)?\s*([0-9,]+)",
    ])
    income_val = re.sub(r"[^0-9]", "", income_raw) if income_raw else ""

    issue_val, issue_lbl = _find_labeled([
        r"(?:issue\s*date|issued\s*on|date\s*of\s*issue|ನೀಡಿದ\s*ದಿನಾಂಕ|ಜಾರಿ\s*ದಿನಾಂಕ)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])

    expiry_val, expiry_lbl = _find_labeled([
        r"(?:valid\s*until|valid\s*upto|valid\s*till|expiry\s*date|expires\s*on|expires|ಮಾನ್ಯತಾ\s*ಅವಧಿ|ಕೊನೆಯ\s*ದಿನಾಂಕ)\s*[:=-]?\s*([0-9]{1,4}[/\-][0-9]{1,2}[/\-][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
    ])

    cert_raw, cert_lbl = _find_labeled([
        r"(?:certificate\s*type|doc(?:ument)?\s*type|ಪ್ರಮಾಣಪತ್ರದ\s*ವಿಧ|ದಾಖಲೆ\s*ವಿಧ)\s*[:=-]\s*([^\r\n,;]+)",
    ])
    if cert_raw:
        cert_val = cert_raw.lower().replace(" ", "_")
    else:
        cert_val, cert_lbl = _infer_certificate_type(cleaned_text, filename="")

    cat_val, cat_lbl = _find_labeled([
        r"(?:social\s*category|caste\s*category|category|ಪ್ರವರ್ಗ|ಜಾತಿ\s*ವರ್ಗ|ವರ್ಗ)\s*[:=-]\s*([^\r\n,;]+)",
    ])
    if not cat_val:
        m_cat = re.search(
            r"\b(SC|ST|OBC|EWS|GM|General|Category[\s-]*(?:I|IIA|IIB|IIIA|IIIB|1|2A|2B|3A|3B)|BPL|APL)\b",
            cleaned_text,
            re.IGNORECASE,
        )
        if m_cat:
            cat_val = m_cat.group(1)
            cat_lbl = False

    # Discard any noise-only OCR artifacts (<2 chars on names)
    if len(name_val) < 2:
        name_val = ""
    if len(father_val) < 2:
        father_val = ""

    raw_pairs = {
        "name": (name_val, name_lbl),
        "father_name": (father_val, father_lbl),
        "dob": (dob_val, dob_lbl),
        "income_amount": (income_val, income_lbl),
        "issue_date": (issue_val, issue_lbl),
        "expiry_date": (expiry_val, expiry_lbl),
        "certificate_type": (cert_val, cert_lbl),
        "category": (cat_val, cat_lbl),
    }

    fields: dict[str, dict[str, Any]] = {}
    flat_values: dict[str, str] = {}
    for key in OCR_FIELDS:
        val, is_lbl = raw_pairs[key]
        conf = _token_confidence_for_value(val, word_confs, base_conf, is_blurry, is_lbl)
        level = _confidence_level(conf, bool(val))
        fields[key] = {
            "value": val,
            "confidence": conf,
            "confidence_level": level,
        }
        flat_values[key] = val

    return {
        "fields": fields,
        "flat_values": flat_values,
        "raw_text_masked": cleaned_text[:800].strip(),
        "mean_ocr_confidence": base_conf if not is_blurry else min(base_conf, 52.0),
        "is_blurry": is_blurry,
        "aadhaar_discarded": aadhaar_discarded,
    }


def extract_document_via_ocr(
    file_path: Path,
    mime_type: str,
    original_filename: str = "",
) -> dict[str, Any]:
    """
    Run pytesseract (eng+kan) and pdf2image (for PDFs) on an uploaded file,
    extract fields with per-field confidence, and discard any Aadhaar/bank/OTP secrets.
    """
    languages = _resolve_ocr_languages()
    all_text_parts: list[str] = []
    all_confs: list[tuple[str, float]] = []
    sharpness_scores: list[float] = []

    if mime_type == "application/pdf":
        if convert_from_path is None:
            raise RuntimeError("pdf2image is not installed.")
        poppler_path = _resolve_poppler_path()
        pages = convert_from_path(
            str(file_path),
            dpi=220,
            first_page=1,
            last_page=5,
            poppler_path=poppler_path,
        )
        for page_img in pages:
            sharpness_scores.append(measure_image_sharpness(page_img))
            txt, confs = _ocr_pil_image(page_img, languages)
            if txt:
                all_text_parts.append(txt)
            all_confs.extend(confs)
    else:
        with Image.open(file_path) as img:
            sharpness_scores.append(measure_image_sharpness(img))
            txt, confs = _ocr_pil_image(img, languages)
            if txt:
                all_text_parts.append(txt)
            all_confs.extend(confs)

    combined_text = "\n".join(all_text_parts).strip()
    min_sharpness = min(sharpness_scores) if sharpness_scores else 0.0
    mean_conf = float(round(mean(c for _, c in all_confs), 1)) if all_confs else 0.0
    is_blurry = min_sharpness < 350.0 or len(all_confs) == 0 or mean_conf < 65.0

    extracted = extract_fields_from_ocr_text(
        raw_text=combined_text,
        word_confidences=all_confs,
        is_blurry=is_blurry,
        filename=original_filename,
    )
    return {
        **extracted,
        "languages_used": languages,
        "sharpness_score": min_sharpness,
        "pages_processed": len(sharpness_scores),
    }
