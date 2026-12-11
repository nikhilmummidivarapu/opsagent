"""Configuration, business limits and model routing.

The refund policy lives here as data, not as prompt text. The agent cannot
change it: the check_refund_policy tool applies it from this file.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    """Read BASE_DIR/.env if it exists. Small, dependency-free, no overwrite."""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()
DATA_DIR = Path(os.environ.get("OPSAGENT_DATA_DIR") or (BASE_DIR / "data"))
DB_PATH = Path(os.environ.get("OPSAGENT_DB_PATH") or (DATA_DIR / "opsagent.db"))
EVAL_DB_PATH = Path(os.environ.get("OPSAGENT_EVAL_DB_PATH") or (DATA_DIR / "eval.db"))

# --- Refund policy (deterministic, enforced by a tool) ---------------------
REFUND_POLICY = {
    # A refund is allowed up to this many days after delivery.
    "max_days_after_delivery": 7,
    # A not-delivered claim is allowed once the promised date is this far past.
    "not_delivered_grace_days": 3,
    # Refunds above this amount need a human approval before money moves.
    "auto_refund_max_paise": 250_000,  # Rs 2,500
    # Only these invoice categories can be refunded.
    "refundable_categories": [
        "damaged",
        "wrong_item",
        "duplicate_charge",
        "not_delivered",
    ],
    # A customer with this flag never gets an automatic refund.
    "blocked_customer_flags": ["fraud_review"],
}

# --- Agent guard rails ----------------------------------------------------
MAX_STEPS = 14            # hard stop, so a run cannot loop forever
MAX_RUN_COST_PAISE = 500  # Rs 5 per run
MAX_REPEAT_CALLS = 2      # same tool + same input this many times is a loop

# --- Models ---------------------------------------------------------------
LLM_MODE = os.environ.get("OPSAGENT_LLM_MODE", "auto")  # auto | heuristic | openai
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
MODEL_CHEAP = os.environ.get("OPENAI_MODEL_CHEAP", "gpt-4o-mini")
MODEL_STRONG = os.environ.get("OPENAI_MODEL_STRONG", "gpt-4o")
# USD per 1M tokens: (input, output)
MODEL_PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}
# An unknown model name is priced like the strong model, so the cost cap works.
FALLBACK_MODEL_PRICE = (2.50, 10.00)
USD_TO_INR = 88.0
# A plan below this confidence is re-done on the strong model (routing).
CONFIDENCE_FLOOR = 0.60

APP_TITLE = "OpsAgent"
APP_SUBTITLE = "Auditable AI agent for back-office work"
