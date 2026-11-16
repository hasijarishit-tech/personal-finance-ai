"""Ingest the sample CSV into a throwaway DB and print how the engine scores it."""
import os, sys, json, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
tmp = tempfile.mkdtemp()
os.environ["PFAI_DATA_DIR"] = tmp
os.environ["PFAI_AUTO_SEED"] = "0"
from app.db.database import init_db, new_session
from app.ingestion.service import IngestionService
from app.ingestion.sources import CsvSource
from app.db import repository as repo
init_db()
s = new_session()
res = IngestionService(s).ingest(CsvSource((ROOT/"data/sample_transactions.csv").read_bytes()), replace=True)
print(res.summary())
rows = repo.all_transactions(s)
manifest = json.load(open(ROOT/"data/sample_anomaly_manifest.json"))
keys = {(m["date"], m["time"], round(m["amount"],2)) for m in manifest}
import collections
lv = collections.Counter(r.risk_level for r in rows if r.direction=="debit")
print("levels", lv)
print("--- injected")
for r in rows:
    k = (r.ts.strftime("%Y-%m-%d"), r.ts.strftime("%H:%M"), round(r.amount,2))
    if k in keys:
        print(f"{r.ts} {r.merchant:24s} {r.amount:>9.0f} score={r.risk_score:>4.0f} {r.risk_level:8s}", [x['code'] for x in r.analysis['reasons']][:5])
print("--- non-injected scoring >= 31")
for r in rows:
    k = (r.ts.strftime("%Y-%m-%d"), r.ts.strftime("%H:%M"), round(r.amount,2))
    if k not in keys and r.risk_score >= 31:
        print(f"{r.ts} {r.merchant:24s} {r.amount:>9.0f} score={r.risk_score:>4.0f} {r.risk_level:8s}", [x['code'] for x in r.analysis['reasons']][:4])
