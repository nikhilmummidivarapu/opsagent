"""Start the app: python run.py  (or py run.py on Windows)."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn  # noqa: E402

from app import config, seed  # noqa: E402


def main() -> None:
    host = os.environ.get("OPSAGENT_HOST", "127.0.0.1")
    port = int(os.environ.get("OPSAGENT_PORT", "8000"))
    result = seed.ensure_seeded()
    print(f"[opsagent] database: {result['db']} (seeded: {result['seeded']})")
    print(f"[opsagent] dashboard: http://{host}:{port}/  legacy admin: http://{host}:{port}/admin")
    uvicorn.run("app.api:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
