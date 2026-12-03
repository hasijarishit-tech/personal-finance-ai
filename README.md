# Personal Finance AI (V2)

An intelligent personal financial monitoring system that **learns one person's normal financial behaviour** and
continuously flags unusual transactions, possible fraud, spending anomalies and financial-health risks.

> Generic fraud detection asks *"does this look fraudulent?"* &nbsp;·&nbsp; Personal Finance AI asks *"does this look unusual for **this person**?"*

It never claims a transaction is definitely fraud. Everything is worded **unusual / suspicious / potential fraud / elevated risk**
and every score comes with the reasons behind it.

| | |
|---|---|
| **Frontend** | React 18 + TypeScript, Tailwind CSS 4, Recharts, Vite |
| **Backend** | Python 3.9+, FastAPI, SQLAlchemy 2 (SQLite → PostgreSQL ready), versioned migrations |
| **Data / ML** | pandas, NumPy, scikit-learn (Isolation Forest), NetworkX; optional XGBoost / Random Forest when labels exist |
| **Tests** | pytest — 200+ tests (ingestion, normalisation, features, behavioural profile, every signal, patterns, risk scoring, feedback loop, real-time pipeline, alerts, monitoring, health, network, assistant, API, edge cases) |

## What's new in V2

* **Persistent behavioural profile** — spending (mean/median/std/percentiles), daily/weekly/monthly patterns, weekday vs weekend,
  normal hours and days, velocity (per hour / per day / bursts), merchant recency (time since first/last), per-category norms. Stored in `behavioural_profiles`.
* **Stronger risk engine** — robust amount anomaly (median/MAD/percentiles), merchant novelty, category and time anomalies, velocity,
  **duplicate detection** (merchant + amount + time + category + description), **spending-spike detection** (daily, category, merchant, weekly, monthly pace). Same state ⇒ same score.
* **Adaptive feedback loop** — *This was me* teaches the baseline; *I don't recognise this* keeps the transaction as a high-risk example and raises the risk of *similar* future activity; *Review later* stays unresolved.
* **Real-time engine** — event pipeline *Validation → Normalisation → Feature engineering → Behavioural analysis → Risk engine → Alert engine → Dashboard* with a per-stage trace shown in the UI.
* **Live monitoring** — Start / Pause / Resume a simulated feed, instant popup alerts for High/Critical, live feed and dashboard updates.
* **Pattern alerts** — rapid transactions, sudden spending bursts, new-merchant bursts, category shifts, duplicate charges.
* **Network analysis (NetworkX)** — top counterparties, repeated transfers, round trips, unusual new payees, location hubs.
* **Financial Health Score (0–100)** — separate from fraud risk, fully explainable.
* **Model monitoring** — volume, alerts, high-risk %, average score, distribution, false-positive and confirmed-suspicious feedback, precision, latency.
* **Assistant V2** — answers from structured data: highest-risk transactions, *why was this flagged*, similar suspicious history, new merchants, normal spending, behaviour change, subscription price rises, category increases, financial health.
* **Dashboard redesign** — answers four questions: *How am I doing? Is anything suspicious? What's happening now? What changed?*

## Product walkthrough

1. **Add data** → upload a bank/card CSV, or load the sample.
2. **Dashboard** → health score, spending, income, net cash flow, savings rate; active alerts, high-risk transactions, risk trend; live status; what changed.
3. **Live monitoring** → *Start live monitoring*; each simulated transaction is scored immediately and risky ones pop up with **This was me / I don't recognise this**.
4. **Transaction detail** (click any row) → behaviour comparison (`₹8,999` vs your normal `₹520`, `+1631%`), every risk factor with points, similar past transactions, pipeline trace, feedback buttons.
5. **Review** → transaction alerts and pattern alerts. **My profile** → what the system learned. **Model monitoring** → how the engine is behaving. **Assistant** → ask questions.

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

## Architecture

```
Data Source  (CSV · manual entry · simulated stream · [future] API / webhook)
    ↓
Transaction Ingestion      ingestion/service.py       event-oriented, idempotent
    ↓
Validation                 ingestion/validation.py    schema checks; refuses credentials (PIN/CVV/OTP/password/token)
    ↓
Normalisation              ingestion/normaliser.py    merchant clean-up, categories, payment types
    ↓
Feature Engineering        features/engineering.py    point-in-time features for ML
    ↓
Behavioural Profile        detection/profile.py       persistent personal baseline (no look-ahead)
    ↓
Risk Engine                detection/signals.py + engine.py + patterns.py + ml/isolation_forest.py
    ↓
Alert Engine               services/alert_engine.py   transaction alerts (High/Critical) + pattern alerts
    ↓
Database                   transactions · alerts · behavioural_profiles · subscriptions · feedback_events · engine_runs
    ↓
Dashboard / AI Assistant   api/routes.py · services/dashboard.py · services/assistant.py · frontend/
```

Full detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Starting-point review of the V1 code: [docs/TECHNICAL_ASSESSMENT.md](docs/TECHNICAL_ASSESSMENT.md).

## Fraud detection methodology (summary)

* **Behavioural baseline** — an incremental profile of *your* trusted transactions. Unusual transactions you haven't confirmed are *quarantined*:
  remembered, but not allowed to make themselves look normal.
* **Statistical anomaly detection** — robust z-scores on log amounts (median / MAD), percentile thresholds, rolling windows,
  same-day-of-month spending pace, per-category and per-merchant history. Averages alone are never used for amounts.
* **Isolation Forest** — an unsupervised cross-check on point-in-time features. It can only *raise* a score slightly; the rules stay primary and explainable.
  Supervised models (XGBoost/Random Forest) are used only if labels exist — a personal CSV has none.
* **Risk score (0–100)** — `weighted = Σ wᵢ·sᵢ` over six signals (default 20/20/15/10/15/20, configurable), calibrated by `100·(1−(1−weighted)^k)`,
  dampened while the baseline is still learning, with escalation floors for very strong single signals. Deterministic: same behavioural state ⇒ same score.
  Levels: **0–30 Low · 31–60 Medium · 61–80 High · 81–100 Critical**; High and Critical raise an alert.
* **Feedback loop** — see below. **Explainability** — every score stores reasons (with codes) and per-factor points that sum to the score:

  ```
  Risk Score: 65/100        New merchant +29 · Category anomaly +22 · Time anomaly +14 · …   Total 65
  ```

Details and formulas: [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

### Feedback loop — how the system learns

| You press | Immediate effect | Effect on the baseline / future scores |
|---|---|---|
| **This was me** | status *Confirmed by you*; alert resolved | transaction joins the baseline (amounts, category, hours, location); merchant becomes trusted; similar legitimate transactions score lower |
| **I don't recognise this** | status *Not recognised*; alert resolved | kept **out** of the baseline; merchant put on a watch list; stored as a high-risk example — later transactions with a similar category + place/time/amount get `SIMILAR_TO_REPORTED` risk |
| **Review later** | stays in the queue | not counted as normal until you decide |

After every decision the whole history is re-scored chronologically so the profile reflects it, and the response says what was learned and how many other
transactions moved. All decisions are kept in `feedback_events` as labelled data that could later train a supervised model (`GET /api/ml/status` shows readiness).

## Real-time architecture

The MVP has no bank connection. A *simulated* feed (`POST /api/stream/next`) and manual entry (`POST /api/transactions/simulate`) emit the same event shape as
`POST /api/ingest/events`. Each event runs the pipeline above and returns the risk score, reasons, any alerts created and per-stage timings
(typically 15–150 ms locally). The UI polls the simulator every ~7 s so the dashboard, feed and alert popups update continuously.

**How a legitimate financial API could connect later:** implement a `TransactionSource` (`ingestion/sources.py`) for the provider — a webhook route, a Kafka/SQS consumer,
or an Account-Aggregator-style poller — that yields events with `date, amount, merchant, direction, id …`. Nothing downstream changes. Provider tokens belong in the
deployment's secret store; this app has no code path that accepts credentials, and refuses payloads that contain them.

## Limitations

* **It detects anomalies, not confirmed fraud.** A holiday, a gift or a one-off purchase looks unusual; a fraudster who mimics your habits does not.
* **Real-time banking integration is not implemented** — the feed is simulated and no bank credentials are handled.
* **Public/synthetic data has limits** — the bundled sample is generated; reported precision/recall describe that data, not real-world performance.
* **False positives are possible**, especially in the first weeks (scores are deliberately dampened until ~25 transactions / 21 days are seen) and for new merchants or trips.
* Single user, no authentication, SQLite by default (PostgreSQL via `PFAI_DATABASE_URL` is supported by design but not tested; needs `psycopg`); no frontend unit tests (type-check + production build only); categorisation is rule-based; confirming a large transaction raises the month-to-date pace seen by later transactions.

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
  db/             SQLAlchemy engine, models, repository, migrations
  ingestion/      sources (CSV / API events / simulated stream) → validation → normaliser → categoriser → service
  features/       point-in-time feature engineering for ML
  detection/      profile.py · signals.py · engine.py (risk scoring) · patterns.py
  ml/             Isolation Forest (unsupervised) · supervised model (only when labels exist)
  network/        NetworkX counterparty graph
  services/       pipeline · alert_engine · profile_store · feedback · dashboard · health · monitoring · assistant
backend/tests/    pytest suite + fixtures/
frontend/src/     React app (pages/, components/, lib/)
data/             sample_transactions.csv, generate_sample.py, (finance.db at runtime)
docs/             ARCHITECTURE.md · METHODOLOGY.md · TECHNICAL_ASSESSMENT.md
```

## Key API endpoints

`POST /api/ingest/csv` · `POST /api/ingest/events` · `POST /api/transactions/simulate` · `POST /api/stream/next` · `GET /api/transactions[/{id}]` ·
`POST /api/transactions/{id}/feedback` · `GET /api/alerts` · `POST /api/alerts/{id}/dismiss` · `GET /api/dashboard` · `GET /api/profile` ·
`GET /api/financial-health` · `GET /api/monitoring` · `GET /api/network` · `POST /api/assistant` · `GET/PUT /api/config/scoring`. Interactive docs at `/docs`.

## Upgrading from V1

Just start V2: the migration runner (`db/migrations.py`) creates the new tables, records versions in `schema_migrations`, and re-scores your existing
transactions once to populate alerts, the profile snapshot and subscriptions. No data is lost.
