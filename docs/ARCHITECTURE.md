# Architecture

## 1. The pipeline

```
 Transaction Source        CSV upload · API/webhook events · simulated stream  (· Kafka/bank aggregator later)
        │  raw dict records
        ▼
 Transaction Ingestion     ingestion/service.py     idempotent (dedupe keys), batch report, audit row
        ▼
 Normalisation             ingestion/normaliser.py  column mapping, amounts, dates, Dr/Cr, merchant clean-up
        │                  ingestion/categorizer.py rule-based category + payment type
        ▼
 Database                  db/models.py             transactions are persisted *before* scoring
        ▼
 Feature Engineering       features/engineering.py  point-in-time features for the ML layer
        ▼
 Behavioural Engine        detection/profile.py     incremental personal baseline (no look-ahead)
        ▼                  detection/signals.py     six explainable signals
 Risk Engine               detection/engine.py      weights → calibrated 0–100 score + explanation
        ▼                  ml/isolation_forest.py   supplementary unsupervised outlier score
 Alert Service             services/alerts.py       status = needs_review, alert card, wording
        ▼
 Database (scores, reasons, status) → API (api/routes.py) → Dashboard (frontend/)
```

Everything after "Transaction Source" is identical for every source — that is what makes the real-time upgrade cheap.

## 2. Two scoring paths, one engine

| Path | Trigger | Code | Cost |
|---|---|---|---|
| **Batch** | CSV upload, user feedback, weight change | `RiskPipeline.rescore_all()` → `run_history()` | one chronological pass, O(n) |
| **Real-time** | `POST /api/transactions/simulate`, `/api/ingest/events`, `/api/stream/next` (≤5 events, in time order) | `RiskPipeline.score_incoming()` | rebuilds the profile from stored rows, scores 1 txn |

Both call `RiskEngine.assess(profile, txn)`. The batch pass feeds the profile one transaction at a time *after* scoring it,
so every transaction is judged only against what was known before it happened (no leakage, same semantics as live traffic).
Out-of-order events (timestamp older than the newest stored row) automatically fall back to the full pass so history stays consistent.

## 3. Connecting a real transaction feed later

Implement `TransactionSource` (`ingestion/sources.py`) — one method, `records()`, yielding dicts with any of the supported
column names — and hand it to `IngestionService.ingest(source)`. Concretely:

* **API / webhook** — already there: `POST /api/ingest/events {"events":[{date,time,merchant,amount,direction,…,id}]}`.
  Provide an `id` for idempotency (a retried webhook is skipped via `dedupe_key`). Add signature verification in the route.
* **Streaming (Kafka/SQS/Pub-Sub)** — a consumer loop that batches events into `EventSource` and calls `ingest()`.
* **Bank aggregator (Account Aggregator / Plaid-style)** — a source that pages the provider API. Tokens belong in the
  deployment's secret store, never in this app's database.

To scale beyond one process: move `RiskPipeline.score_incoming` behind a queue worker and persist the profile snapshot
(`BehaviouralProfile` is plain Python state) per user instead of rebuilding it per event.

## 4. Module responsibilities

| Package | Responsibility | Depends on |
|---|---|---|
| `api/` | validation, HTTP status codes, response shaping | services, db |
| `ingestion/` | getting messy rows into `NormalisedTransaction` | domain |
| `features/` | vectorised, leak-free feature frames | pandas |
| `detection/` | **pure** behavioural + risk logic (no DB, no HTTP) | domain, numpy |
| `ml/` | Isolation Forest, optional supervised model | scikit-learn |
| `services/` | orchestration (pipeline), dashboard aggregates, assistant, feedback | all of the above |
| `db/` | ORM models and every SQL statement | SQLAlchemy |

`detection/` has no I/O, which is why it is unit-tested with hand-built profiles and is reusable in a streaming worker.

## 5. Data model (`db/models.py`)

* `transactions` — facts (`ts, merchant, amount>0, direction, txn_type, category, location, description`), provenance
  (`source, dedupe_key, external_id`), derived assessment (`risk_score, risk_level, ml_score, confidence, analysis JSON`),
  and review state (`status, feedback, feedback_at`). `analysis` stores the full explanation so history is auditable.
* `feedback_events` — append-only audit of "This was me" / "I don't recognise this" / "Review later".
* `ingestion_batches` — what was uploaded, accepted, rejected, deduplicated.
* `settings` — JSON scoring configuration (weights, curve, thresholds).

No credential, card-number, PIN or token column exists. SQLite is used by default; set `PFAI_DATABASE_URL` for PostgreSQL
(only portable types — `JSON`, `Float`, `DateTime` — are used).

Statuses: `clear` · `needs_review` (score ≥ alert threshold, default 61) · `verified` · `reported` · `review_later`.

## 6. Feedback loop

`apply_feedback()` stores the decision, then re-runs the chronological pass:

* **This was me** → the transaction is *trusted*: it joins the baseline statistics and its merchant is added to the user's
  trusted merchants (novelty → 0). Later transactions of that kind score lower. (Demonstrated by a test: 63 → 29.)
* **I don't recognise this** → excluded from the baseline, merchant put on a watch list (novelty = 1, reason shown).
* **Review later** → stays in the queue; not counted as normal.

## 7. Frontend

Vite + React + TypeScript. `lib/api.ts` is the only place that talks HTTP (Vite proxies `/api` → `:8000`;
in production FastAPI serves `frontend/dist`). Global UI state (refresh counter, drawer, modals, toasts) is in `context.tsx`;
every page refetches when `refreshKey` changes, so a simulated transaction or feedback click updates the whole app.

## 8. Testing strategy

`backend/tests` (139 tests, ~45 s): unit tests for parsing/normalisation/features/signals, scenario tests that run the
sample dataset end-to-end and assert the injected anomalies are caught *and* that ordinary behaviour stays quiet,
and API tests via FastAPI's `TestClient` against an isolated temp database per test.
