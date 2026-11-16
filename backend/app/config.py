"""Application configuration.

Financial data (the SQLite file, uploaded CSVs) lives under ``data/`` and is
deliberately separate from application logic. Everything is overridable with
environment variables so PostgreSQL can be used later:

    PFAI_DATABASE_URL=postgresql+psycopg://user:pass@host/db
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return Path(os.getenv("PFAI_DATA_DIR", str(PROJECT_ROOT / "data")))


def database_url() -> str:
    return os.getenv("PFAI_DATABASE_URL", f"sqlite:///{data_dir() / 'finance.db'}")


def auto_seed() -> bool:
    return os.getenv("PFAI_AUTO_SEED", "1") == "1"


def sample_csv_path() -> Path:
    return PROJECT_ROOT / "data" / "sample_transactions.csv"


def frontend_dist() -> Path:
    return PROJECT_ROOT / "frontend" / "dist"


DEFAULT_USER = "default"

# --------------------------------------------------------------------------
# Scoring configuration (all of this is editable at runtime via the API/UI and
# persisted in the `settings` table).
# --------------------------------------------------------------------------
DEFAULT_SCORING: Dict[str, Any] = {
    # Relative importance of each behavioural component. Normalised to sum to 1.
    "weights": {
        "amount": 0.20,
        "merchant": 0.20,
        "category": 0.15,
        "time": 0.10,
        "velocity": 0.15,
        "deviation": 0.20,
    },
    # Calibration curve: score = 100 * (1 - (1 - weighted_sum) ** exponent).
    # Higher exponent => several moderate signals combine into a higher score.
    "curve_exponent": 1.6,
    # Transactions at or above this score enter the "needs review" queue.
    "alert_threshold": 61,
    # Debits needed before the baseline is considered fully trained.
    "min_history": 25,
    # How much the (supplementary) Isolation Forest can lift a rule-based score.
    "ml_blend": 0.15,
    "ml_enabled": True,
    # Escalation floors: a very strong single signal sets a minimum score.
    "floors": {
        "velocity": {"signal": 0.9, "floor": 45},
        "amount": {"signal": 0.85, "floor": 50},
        "deviation": {"signal": 0.9, "floor": 58},
    },
}


def default_scoring() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_SCORING)
