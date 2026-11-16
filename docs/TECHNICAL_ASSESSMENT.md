# Technical assessment (start of V2)

Performed before any V2 change: read the whole repository, ran the app and the test suite (139 tests green).

## What already worked (preserved)
* CSV ingestion + normalisation + categorisation, idempotent re-upload, rejected-row reporting
* Incremental, leak-free behavioural profile; six explainable signals; calibrated weighted score; configurable weights
* Isolation Forest (supplementary), optional supervised module, point-in-time feature engineering
* Feedback loop (trust / watch-list / review-later) with full re-score; AI assistant over real data; subscription detection
* FastAPI + SQLAlchemy + React/TypeScript UI, 139 tests

## What needed improvement
| Gap | V2 resolution |
|---|---|
| Profile existed only in memory, rebuilt per request; thin metrics | Persisted `behavioural_profiles` snapshot; weekday/weekend, daily/weekly/monthly, velocity, merchant recency, per-category period metrics |
| Duplicate detection ignored category/description; no merchant/daily spike signals | Duplicate confidence uses merchant+amount+time+category+description; new daily-spend and merchant-month spike sub-signals |
| "I don't recognise this" only blacklisted the merchant | Reported transactions are kept as high-risk examples; similar category/place/hour/amount raises future risk (`SIMILAR_TO_REPORTED`) |
| No multi-transaction pattern detection | `detection/patterns.py` (5 patterns) -> persisted Pattern Alerts |
| Alerts were just a transaction status | `alerts` table, `AlertEngine`, dismiss/resolve lifecycle |
| Ingestion had no explicit validation stage; credentials not guarded | `ingestion/validation.py`; events/CSVs containing password/PIN/CVV/OTP/token fields are refused |
| Live stream lived in a modal, tracing invisible | Live monitoring page + dashboard card, pause/resume, popup alerts, per-stage pipeline trace |
| Single "financial risk" number mixing concerns | Separate Financial Health score (0-100, explainable) |
| No model monitoring | `/api/monitoring` + Model monitoring page |
| No counterparty analysis | NetworkX layer |
| Subscriptions not persisted; no migrations | `subscriptions` table; versioned migration runner (V1 databases upgrade in place) |

## Refactored vs left alone
* **Extended, not rewritten:** `BehaviouralProfile`, `signals.py`, `RiskEngine`, `RiskPipeline`, `IngestionService`, `assistant.py`, `dashboard.py`.
* **New modules:** `detection/patterns.py`, `services/alert_engine.py`, `services/profile_store.py`, `services/health.py`, `services/monitoring.py`, `network/graph.py`, `ingestion/validation.py`, `db/migrations.py`.
* **Deliberately unchanged:** scoring formula and default weights (documented in METHODOLOGY.md), CSV normaliser, ML modules, the API shape used by V1 clients (new fields were added; none removed).
