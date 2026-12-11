"""Run the evaluation suite from the terminal.

    py eval.py             # all cases
    py eval.py --limit 20  # a quick subset
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import seed  # noqa: E402
from app.evals import runner  # noqa: E402


def main() -> None:
    seed.ensure_seeded()
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    summary = runner.run_evals(limit=limit)
    print(json.dumps(summary, indent=2))
    print("\nBy scenario:")
    for name, value in summary["per_scenario"].items():
        print(f"  {name:26s} {value['correct']:3d}/{value['total']:3d}  {value['accuracy'] * 100:5.1f}%")


if __name__ == "__main__":
    main()
