# YojanaGraph
**Proactive Welfare Entitlement & Document-Mismatch Predictor**

YojanaGraph helps Indian citizens discover government welfare schemes and scholarships they may qualify for, and flags document problems — before they apply, not after rejection.

---

## The Problem

Many citizens miss out on welfare schemes and scholarships, or get applications rejected, for avoidable reasons:

- They don't know which schemes they may qualify for.
- Their name, father's name, or date of birth is spelled differently across documents.
- A certificate (e.g. income certificate) has expired.
- They only discover these problems *after* applying, and then have to travel between offices to fix them.

## Our Solution

YojanaGraph tells citizens what they may qualify for and what's wrong with their documents before they apply, and shows exactly which office to visit to fix each problem.

Unlike a generic scheme finder, YojanaGraph tells you exactly which office — Tahsildar, school, UIDAI, RTO — to visit to fix each specific problem.

---

## What It Does

### 1. Profile & Scheme Matching
The citizen enters their details once (name, age, state, district, income, category, occupation, education). Each scheme is shown as:
- **Potential Match**
- **More Information Required**
- **Does Not Match Known Criteria**

Every result comes with a plain-language reason. The app never promises guaranteed eligibility or government approval.

### 2. Document Check
Detects:
- Name spelling differences
- Different name order
- Father's name mismatches
- Date of birth conflicts
- Expired or expiring certificates
- Income limit mismatches

### 3. Where to Correct It
For every problem found, the app names the responsible office (e.g. Tahsildar office for an income certificate, UIDAI for Aadhaar, the school/board for a marks card) and what to carry. Nothing is shown when documents are fine.

### 4. Review & Confirm
The citizen reviews all collected data and check results in one place, edits anything incorrect, and confirms before proceeding. No application proceeds silently.

### 5. Application Pack
Once confirmed, the app prepares:
- A downloadable PDF summary
- Copy-ready fields for the official government portal
- A required-documents checklist
- A link to the official portal (shown only when the scheme's source is verified)

### 6. Document Upload with OCR
Citizens can upload a document instead of typing details. Extracted values are shown in editable fields for the citizen to check and confirm — OCR output is never trusted blindly.

### 7. English and Kannada
Interface available in both languages.

### 8. Privacy by Design
- Aadhaar numbers are never stored in full — only the last 4 digits are kept.
- PAN numbers are stored encrypted and shown masked.
- OTPs and passwords are never stored in plaintext.
- Bank account numbers are never stored.
- Every application is private to its owner; access is checked on every request.

---

## Trust & Accuracy Rules

- Every scheme carries a verification status: **Verified**, **Partially Verified**, **Pending Verification**, **Discontinued**, or **Unknown**, along with an official source link.
- Missing information is always shown as *not yet verified* — never guessed or invented.
- The app performs **text comparison only**. It does not verify that a document is genuine.
- Applications end at **"Prepared for Submission"** — never "Submitted." The citizen submits on the official government portal themselves.
- No scheme data, eligibility criteria, benefit amount, or deadline is invented. Unverified fields are explicitly marked.

---

## Tech Stack

- **Backend:** Python, Flask
- **Database:** SQLite
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5
- **PDF Generation:** ReportLab
- **OCR:** Tesseract (eng + kan)
- **Version Control:** Git, GitHub

---

## Project Structure

```
YojanaGraph/
├── app.py
├── config.py
├── models.py
├── security.py
├── engine.py                  # Eligibility matching engine
├── doc_predictor.py            # Document mismatch / OCR logic
├── pdf_generator.py
├── office_guidance.py          # Document → correction office mapping
├── schemes.json                # Scheme catalog
├── requirements.txt
├── .env.example
├── instance/                   # SQLite database (not committed)
├── uploads/                    # Temporary document uploads (not committed)
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── profile.html
│   ├── schemes.html
│   ├── review.html
│   ├── edit_application.html
│   └── admin.html
├── static/
│   ├── style.css
│   └── script.js
└── tests/
```

---

## Setup

```bash
# Clone the
