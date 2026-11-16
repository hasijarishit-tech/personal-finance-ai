# Personal Finance AI

A personal financial-intelligence and **behavioural anomaly detection** MVP.

> *Don't just detect generic fraud. Detect behaviour that is unusual for this specific user.*

Upload a bank/card CSV (or use the bundled sample), and the app learns **your** normal spending, scores every
transaction 0–100 against **your own** baseline, explains *why* anything looks unusual, and lets you teach it with
one tap ("This was me" / "I don't recognise this"). It never claims to confirm fraud — it says
**"potentially suspicious"**.

| | |
|---|---|
| **Frontend** | React 18 + TypeScript, Tailwind CSS 4, Recharts, Vite |
| **Backend** | Python 3.9+, FastAPI, SQLAlchemy 2 (SQLite → PostgreSQL ready) |
| **Data / ML** | pandas, NumPy, scikit-learn (Isolation Forest); optional XGBoost / Random Forest when labels exist |
| **Tests** | pytest — 139 tests (ingestion, normalisation, features, scoring, anomaly detection, API, edge cases) |

## Quick start

Requirements: Python ≥ 3.9, Node ≥ 18.

```bash
make setup      # venv + deps + sample data   (or follow the manual steps below)
make backend    # terminal 1 → http://localhost:8000   (Swagger UI at /docs)
make frontend   # terminal 2 → http://localhost:5173
```

Open **http://localhost:5173**. The sample dataset (≈1,000 transactions over 12 months, with injected anomalies)
loads automatically on first start, so the dashboard works immediately.

Single-process alternative: `make serve` builds the UI and serves everything from http://localhost:8000.

<details><summary>Manual setup</summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
python data/generate_sample.py                     # (re)creates data/sample_transactions.csv
cd backend && uvicorn app.main:app --reload --port 8000

# in another terminal
cd frontend && npm install && npm run dev
```
</details>

Run the tests: `make test` (or `cd backend && python -m pytest`).

## Trying the full workflow

1. **Add data** → upload your own CSV, or *Load sample dataset*. Columns are auto-detected (`Date`, `Narration/Merchant`,
   `Amount` *or* `Debit`/`Credit`, optional time/type/category/location). `₹`, commas, `Cr/Dr`, `dd/mm/yyyy` are all handled;
   bad rows are reported with the reason instead of silently dropped.
2. **Dashboard** → spending, income, cash flow, risk score, categories, merchants, subscriptions, risk trend, top alert reasons.
3. **Review** → each flagged transaction shows its score and reasons. Press *This was me*, *I don't recognise this*, or
   *Review later*. The decision feeds back into your behavioural profile and re-scores your history.
4. **Simulate transaction** (button top-right) → enter merchant/amount/date/category and get an instant, explained risk
   assessment. Presets reproduce the demo cases (e.g. `XYZ Store ₹8,999 at 2:47 AM`). The *Live stream* tab simulates a bank
   pushing transactions in real time.
5. **Assistant** → ask "Why did I spend more this month?", "Show me suspicious transactions", "Do I have recurring subscriptions?"…
6. **My profile** → see exactly what the system learned about you. **Methodology** → change the scoring weights live.

## Security & privacy

* Only transaction facts are stored (date, merchant, amount, type, category, location, description). **No** passwords, UPI PINs,
  card numbers/CVVs or credentials are requested or modelled (there is a test asserting this).
* Financial data lives in `data/` (SQLite file, git-ignored) — separate from application code in `backend/app` and `frontend/src`.
* **Nothing is sent to external services.** The assistant is a local, deterministic query engine over your data
  (so it cannot hallucinate numbers). `AnswerNarrator` in `services/assistant.py` is the one hook where a developer could
  *explicitly* plug in an external LLM for wording; it is off by default.
* CORS is limited to the local dev origin. This MVP is single-user and has no authentication — put it behind auth before any
  multi-user or hosted deployment (`user_id` is already on every row).

## Project layout

```
backend/app/
  api/            HTTP routes + request schemas (thin)
  db/             SQLAlchemy engine, models, repository (all SQL)
  ingestion/      sources (CSV / API events / simulated stream) → normaliser → categoriser → service
  features/       point-in-time feature engineering for ML
  detection/      behavioural profile, signals, risk engine   ← fraud / anomaly engine
  ml/             Isolation Forest (unsupervised) · supervised model (only when labels exist)
  services/       pipeline, alerts, feedback, dashboard, AI assistant
backend/tests/    pytest suite + fixtures/
frontend/src/     React app (pages/, components/, lib/)
data/             sample_transactions.csv, generate_sample.py, (finance.db at runtime)
docs/             ARCHITECTURE.md, METHODOLOGY.md
```

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — pipeline, modules, real-time design, data model, how to plug in a live feed.
* [docs/METHODOLOGY.md](docs/METHODOLOGY.md) — the fraud/anomaly detection method, signal definitions, scoring formula, limits.

## Known limitations (honest list)

* Single user, no auth, SQLite by default (set `PFAI_DATABASE_URL` to use PostgreSQL — requires `pip install psycopg[binary]`).
* Needs roughly a month of history before scores are fully trusted; until then they are deliberately dampened.
* Categorisation is rule-based (≈50 known merchants + keywords); unknown merchants fall back to "Other" unless the CSV has a category.
* Scores are anomaly signals, not fraud verdicts. A holiday or a genuine large purchase will look unusual — that is what the
  "This was me" button is for.
* Whole-history re-scoring on feedback is O(n) per click — fine for tens of thousands of rows, not millions.
