# YojanaGraph (ಯೋಜನಾಗ್ರಾಫ್)

Built for **HackBites 4.0 (GAT, Bengaluru)** — **Connectivity** Theme.

YojanaGraph bridges the gap between citizens and Central/Karnataka welfare schemes by combining:
1. **Eligibility & Conflict Knowledge Graph** (`data/schemes.json` + exact Maximum Weight Independent Set conflict resolver).
2. **Pre-Submission Document-Mismatch Predictor** (in-memory fuzzy name matching, expiry detection, income limit verification, readiness score 0–100%, and Fix-Before-Applying checklist).
3. **Rural + Urban Low-Connectivity Readiness** (English + Kannada UI toggle, client-side offline evaluation fallback, and `IndexedDB` + `localStorage` volunteer sync queue).

## Privacy & Synthetic Data First
- Uses synthetic/mock sample documents only.
- Uploaded files are processed **strictly in memory** (`parse_uploaded_document_in_memory`) — zero images, PDFs, or PII are stored on disk or external databases.
- Works **100% deterministically without an LLM API key** (`GEMINI_API_KEY` is optional).

## Project Structure
```text
yojanagraph/
├── .env.example
├── .gitignore
├── requirements.txt
├── README.md
├── data/
│   └── schemes.json              # 15 Central + Karnataka schemes with conflict edges
├── backend/
│   ├── __init__.py
│   ├── app.py                    # Flask REST API + static SPA server
│   ├── engine.py                 # Eligibility rule engine + MWIS conflict resolver
│   └── doc_predictor.py          # In-memory parser + fuzzy mismatch & readiness engine
├── static/
│   ├── index.html                # Single-page responsive app
│   ├── styles.css                # Offline-ready CSS design system
│   ├── i18n.js                   # English + Kannada (ಕನ್ನಡ) translations
│   ├── graph.js                  # Interactive SVG Knowledge Graph
│   └── app.js                    # Presets, client offline fallback, IndexedDB sync queue
└── tests/
    ├── test_engine.py
    └── test_doc_predictor.py
```

## Quick Local Run Commands (Windows PowerShell)

```powershell
cd yojanagraph
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python backend\app.py
```
Then open **http://127.0.0.1:5050** in your browser.

Run automated tests:
```powershell
pytest -v
```

## 2-Minute Live Demo Walkthrough Checklist
1. **0:00–0:25 — Intake & Knowledge Graph:** Click **"Student / Scholarship"** preset -> show 6 simple inputs -> point out the interactive graph showing green **Optimal Pick** nodes (`Vidyasiri` vs `NSP` vs `SSP Merit`), red dashed conflict edges, and total optimal annual benefit (`₹`). Click a red `!` conflict badge on the graph to explain why double-claiming is prevented.
2. **0:25–0:55 — Document Mismatch Predictor (Failure Caught):** Click **"Load Sample Mismatch Profile"** -> show Readiness Score dropping into red (`HIGH REJECTION RISK`) due to `"Ramesh K"` / `"Suresh M"` fuzzy name mismatch, expired income certificate, and certified income exceeding scheme ceiling -> highlight the **Fix-Before-Applying Checklist**.
3. **0:55–1:20 — Clean Profile Recovery:** Click **"Load Sample Clean Profile"** -> Readiness jumps to `100% READY TO SUBMIT`.
4. **1:20–2:00 — Rural Connectivity & Kannada Demo:** Click **"ಕನ್ನಡ / EN"** to switch the entire UI + graph + conflict explanations to Kannada. Click **"Simulate Offline"**, click **"Save to Offline Queue"**, then click **"Go Back Online"** and **"Sync Queued Profiles"** to demonstrate rural volunteer offline-first sync.
