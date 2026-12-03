# Fraud & anomaly detection methodology

**Goal:** find transactions that are unusual *for this user* and explain why. The system estimates
*risk*; it cannot know intent, so output is worded "unusual" / "potentially suspicious", never "fraud".

## 1. Why anomaly detection, not a fraud classifier

A personal CSV has no fraud labels, and a global classifier (e.g. the popular credit-card Kaggle models) learns what
fraud looks like for *everyone* — useless for deciding whether ₹8,999 at 2:47 AM is odd for **you**. So the primary
engine is a **personal behavioural baseline with statistical tests**, and ML is an *additional* cross-check:

| Layer | Technique | Role |
|---|---|---|
| Rules + statistics | robust z-scores, percentiles, rolling windows, historical baselines | **primary**, fully explainable |
| Unsupervised ML | Isolation Forest on point-in-time features | supplementary; can raise a score modestly, never lowers it |
| Supervised ML | XGBoost (if installed) / Random Forest | **only** when ≥20 labels with ≥5 of each class exist (e.g. from your own review decisions, or a labelled dataset a developer supplies). Reports cross-validated average precision. Not in the default scoring path. |

## 2. The baseline (`detection/profile.py`)

Built incrementally, in time order, from the user's *trusted* debits:

* amounts: median, MAD, mean, std, p90/p95/p99, per-category and per-merchant amount history
* frequency: per active day, per week/month; daily count distribution; burst history (txns in prior 30 min)
* categories: share of transactions, months in which each category appears
* merchants: count, first/last seen, average amount; user-trusted and watch lists
* time of day: hour histogram of *interactive* payments (UPI/card/ATM) — auto-debits and transfers legitimately run at any hour
* locations, monthly spend by day-of-month, rolling 7-day spend, per-category daily totals

**Quarantine.** A transaction that scores at/above the alert threshold (and is not confirmed by the user) is remembered
as "seen" but is *not* added to the baseline statistics — otherwise one fraudulent ₹60,000 purchase would make the next
one look normal. "This was me" releases it into the baseline.

**Learning period.** `confidence = min(history_debits / 25, history_days / 21)`. Scores are multiplied by
`0.4 + 0.6·confidence` and capped at `20 + 20·confidence` until the baseline is trained.

## 3. The six signals (each 0 → 1)

| Signal | Definition |
|---|---|
| **Amount** (`amount_signal`) | Robust z = (ln amount − median ln) / max(1.4826·MAD, floor), against the *most specific* reference with enough data: merchant (≥3 txns, floor 0.15) → category (≥6, floor 0.35) → global (≥8, floor 0.35). `score = clip((z−2)/4)`. An amount within 10 % of a previous amount at the same merchant scores 0 (rent, subscriptions). |
| **Merchant novelty** | By number of trusted prior transactions: 0 → 1.0 (0.85 if seen only in quarantined ones), 1 → 0.45, 2 → 0.25, 3–4 → 0.10, ≥5 → 0. User-trusted → 0; user-reported → 1.0. |
| **Category** | `1 − share/8 %` of transactions (1.0 if never seen); ×0.1 if the category appeared in ≥3 distinct months (rent, insurance are rare but regular), ×0.5 if ≥3 occurrences. |
| **Time** | Hour-of-day probability with ±1 h smoothing: `1 − p/3 %`. Not applied to auto-debits/transfers or untimed rows. |
| **Velocity** | Noisy-OR of: **burst** (prior txns in 30 min vs the user's 95th-percentile burst), **near-duplicate** (same merchant, amount ±2 %: ≤15 min 0.95, ≤2 h 0.7, ≤24 h 0.3), **daily spike** (z of today's count vs the user's active-day counts). |
| **Behavioural deviation** | Max of sub-signals (+25 % of the runner-up): **monthly pace** (month-to-date incl. this txn vs the same-day-of-month cumulative spend of prior months), **weekly spike** (7-day spend vs weekly average), **category-month** (vs that category's normal month), **category-24 h** (spend in the category in the last 24 h vs its heaviest typical days), **merchant concentration** (new merchants only), **location** (never-seen 0.7 / rare 0.35). Spike terms are gated by the transaction's share of the total so later small purchases in a heavy month don't inherit the alarm. |

## 4. Risk score (`detection/engine.py`)

```
weighted = Σ wᵢ·sᵢ                          wᵢ configurable, normalised to sum 1
risk     = 100 · (1 − (1 − weighted)^k)     k = curve exponent (default 1.6)
risk    *= 0.4 + 0.6·confidence             (learning period)
floors   : velocity ≥ 0.9 → ≥ 45 ; amount ≥ 0.85 → ≥ 50 ; deviation ≥ 0.9 → ≥ 58      (scaled by confidence)
risk     = max(risk, (1−b)·risk + b·100·ML) b = ML blend (default 0.15)
```

Default weights: amount 20 %, merchant 20 %, category 15 %, time 10 %, velocity 15 %, deviation 20 %
(`config.py`, editable at runtime on the **Methodology** page; changes persist in the `settings` table and trigger a re-score).

*Why a calibration curve and floors?* A plain weighted sum caps a single maxed-out signal at its weight (20 points), so an
obvious duplicate charge would look "Low". The convex curve lets several moderate signals compound; floors encode the
common-sense rule that a very strong single signal (a duplicate charge, a 28× larger payment) deserves attention on its own.

Levels: **0–30 Low · 31–60 Medium · 61–80 High · 81–100 Critical**. Review queue = score ≥ `alert_threshold` (61).
Incoming credits are not scored.

## 5. Explainability

Every assessment stores: headline, score, per-factor `{weight, signal, points}` (points sum to the score), ordered
human-readable reasons with codes (`NEW_MERCHANT`, `LARGE_AMOUNT`, …), and — for ordinary transactions — positive reasons
("Familiar merchant (12 previous transactions)"). Example reasons, generated from the user's own numbers:

* *First transaction with this merchant*
* *Amount is 28x your usual spend at Amazon (₹54,999 vs typical ₹1,930) — larger than any previous transaction you've made*
* *You have never spent in the "Electronics" category before*
* *Transaction occurred at 2:47 AM, outside your normal spending hours (you usually spend between 8 AM and 11 PM)*
* *A near-identical transaction (₹486 at Swiggy) occurred 3 minutes earlier*

## 6. Results on the bundled sample (deterministic, seed 42)

1,028 transactions / 12 months, 17 injected anomalies (large purchase at a known merchant, overseas ATM at night, duplicate
charge, subscription price jump, unknown auto-debit, card-testing burst, new-merchant night purchases, shopping spree, …).

| Measure | Result |
|---|---|
| Injected anomalies scoring ≥ 61 (High+) | 9 / 17 |
| Injected anomalies scoring ≥ 31 (flagged) | 13 / 17 |
| Ordinary debits since Jan 2026 scoring ≥ 61 | 4 / 825 (0.5 %) |
| …scoring ≥ 31 | 26 / 825 (3.2 %) — mostly new restaurants and the legitimate Goa trip |

The 4 injected rows *not* flagged are the first of the duplicate pair (individually indistinguishable from a normal order —
by design it is the second that is flagged) and the first three purchases of the shopping spree, whose cumulative effect only
becomes visible by the fourth. Bounds on these results (every headline anomaly flagged; under 3 % of ordinary debits at High+) are asserted in `tests/test_anomaly_detection.py` so regressions are caught.
They describe a *synthetic* dataset; real-world precision/recall will differ and needs real labelled feedback to measure.

## 7. Limitations

* Cannot know intent: a legitimate holiday or a gift is *unusual*; a fraudster who copies your habits is not.
* New merchants are inherently "novel" — the weights keep a lone new merchant at Medium at most.
* Categorisation and merchant normalisation are rule-based.
* ML/Isolation Forest needs ≥60 prior debits; supervised models need labels.
* Not a substitute for your bank's own fraud controls. If you don't recognise a transaction, contact your bank or card issuer.


---

# V2 additions

## 8. Duplicate and spike detection

*Duplicate charge* (velocity signal): same merchant and amount within ±2 %. Gap ≤15 min → 0.95, ≤2 h → 0.70, ≤24 h → 0.30 (only for non-trivial amounts). Confidence ×0.85 if the **category** differs and ×0.85 if the
**descriptions** differ, so a refund and a charge for the same amount are not confused with a duplicate.

*Spend spikes* (behavioural-deviation signal, all gated by the transaction's share of the total so later small purchases don't inherit the alarm): month-to-date pace vs the same day of previous months,
7-day vs weekly average, **24 h total vs the heaviest typical days** (skipped for fixed recurring charges), category 24 h and category-month, **merchant-month vs that merchant's normal month**, merchant concentration, location.

## 9. Learning from feedback

* **Confirmed** transactions are folded into the baseline (amount history per merchant/category, hour histogram, locations, month totals) and the merchant becomes trusted.
* **Reported** transactions are excluded from the baseline but stored as examples. A new transaction scores `SIMILAR_TO_REPORTED` (inside *Behavioural deviation*) from agreement with an example:
  same category 0.35 + same location 0.25 + within ±2 h 0.15 + amount within 0.5–2× 0.25; only same-category matches ≥0.6 fire.
* Reported merchants get novelty = 1 and a watch-list reason.
* Because the engine is deterministic and incremental, "same transaction + same behavioural state ⇒ same score" holds; feedback changes the *state*, which is why the same transaction scores differently afterwards.
* Feedback rows are labelled data: `ml/supervised.py` trains only after ≥20 labels with ≥5 of each class.

## 10. Pattern alerts

See ARCHITECTURE.md §11. Patterns reuse the baseline's own norms (normal burst = 95th percentile of prior bursts; heaviest typical day = 95th percentile of daily spend; weekly norm and heaviest prior week per category),
so thresholds adapt per user rather than being global constants.

## 11. Financial Health Score

`score = 0.30·savings + 0.15·cash_flow + 0.20·stability + 0.15·recurring + 0.20·unusual` where each component is 0–100:
savings = clip(savings_rate / 20 %); cash_flow = share of recent months with positive net flow; stability = 1 − (CV of monthly spend − 0.10)/0.40;
recurring = 1 − (recurring/income − 40 %)/40 %; unusual = 1 − (flagged-and-unconfirmed spend share)/15 %.
Labels: ≥80 Excellent · ≥65 Good · ≥45 Fair · else Needs attention. It does not use the fraud risk score except through the "unusual spending" share.

## 12. Results on the bundled sample (V2)

1,028 transactions, 17 injected anomalies (salary raised to ₹1,35,000 so the sample persona is financially plausible). Alerts raised: transaction alerts for every High/Critical debit; pattern alerts include the card-testing burst
(4 transactions in 4 minutes), the duplicate Swiggy charge, the shopping spree and the Goa trip (a *legitimate* category shift the user can dismiss). Bounds are asserted in `tests/test_anomaly_detection.py` and `tests/test_v2_*.py`.
