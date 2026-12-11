"""Test the OpenAI planner path against a local stub. No key, no network cost.

Run:
    py test_openai_mode.py

Checks:
1. the cheap model is called and tokens/cost are recorded
2. a low-confidence answer is routed to the strong model, cost summed
3. a dead endpoint falls back to local rules and marks the plan "degraded"
4. the full eval suite runs in openai mode, scores 158/158, and records cost

The eval writes one openai row into the live dashboard history, so the two
modes can be compared side by side.
"""

from __future__ import annotations

import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import stub_openai  # noqa: E402
from app import config, planner, seed  # noqa: E402
from app.evals import runner  # noqa: E402

REFUND_TICKET = {
    "subject": "Broken table leg",
    "body": "My dining table from order ORD-1001 arrived with a broken leg. I want a refund.",
}
OTHER_TICKET = {
    "subject": "Thank you",
    "body": "Hello team, thanks for the fast delivery last week. Keep it up.",
}


def check(label: str, ok: bool, detail) -> dict:
    print(f"{'PASS' if ok else 'FAIL'}  {label}: {detail}")
    return {"label": label, "ok": ok, "detail": detail}


def main() -> None:
    results: list[dict] = []
    server = stub_openai.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    config.LLM_MODE = "openai"
    config.OPENAI_API_KEY = "stub-key"
    config.OPENAI_BASE_URL = f"http://127.0.0.1:{port}/v1"

    try:
        # 1. cheap model answers, usage is billed
        first = planner.plan(REFUND_TICKET)
        expected_cost = planner._price(config.MODEL_CHEAP, stub_openai.PROMPT_TOKENS, stub_openai.COMPLETION_TOKENS)
        results.append(
            check(
                "cheap model path",
                first["model"] == config.MODEL_CHEAP
                and first["intent"] == "refund_request"
                and first["order_ref"] == "1001"
                and first["tokens"] == stub_openai.PROMPT_TOKENS + stub_openai.COMPLETION_TOKENS
                and first["cost_paise"] == expected_cost > 0,
                {k: first[k] for k in ("model", "intent", "order_ref", "confidence", "tokens", "cost_paise")}
                | {"expected_cost_paise": expected_cost},
            )
        )

        # 2. low confidence on the cheap model is routed to the strong model
        routed = planner.plan(OTHER_TICKET)
        cheap_only = planner._price(config.MODEL_CHEAP, stub_openai.PROMPT_TOKENS, stub_openai.COMPLETION_TOKENS)
        strong_only = planner._price(config.MODEL_STRONG, stub_openai.PROMPT_TOKENS, stub_openai.COMPLETION_TOKENS)
        results.append(
            check(
                "routing to strong model",
                routed["model"] == config.MODEL_STRONG
                and routed.get("routed_from") == config.MODEL_CHEAP
                and routed["tokens"] == 2 * (stub_openai.PROMPT_TOKENS + stub_openai.COMPLETION_TOKENS)
                and routed["cost_paise"] == cheap_only + strong_only > 0,
                {
                    "model": routed["model"],
                    "routed_from": routed.get("routed_from"),
                    "tokens": routed["tokens"],
                    "cost_paise": routed["cost_paise"],
                    "expected_cost_paise": cheap_only + strong_only,
                },
            )
        )

        # 3. a failing provider degrades to local rules, it does not crash
        config.OPENAI_BASE_URL = "http://127.0.0.1:9/v1"
        degraded = planner.plan(REFUND_TICKET)
        results.append(
            check(
                "fallback on provider error",
                degraded.get("degraded") is True
                and degraded["model"] == "heuristic"
                and degraded["intent"] == "refund_request",
                {"degraded": degraded.get("degraded"), "model": degraded["model"], "intent": degraded["intent"]},
            )
        )

        # 4. full suite in openai mode
        config.OPENAI_BASE_URL = f"http://127.0.0.1:{port}/v1"
        seed.ensure_seeded()
        summary = runner.run_evals()
        models_seen = sorted(set(stub_openai.Handler.calls))
        results.append(
            check(
                "full eval in openai mode",
                summary["total"] == 158
                and summary["accuracy"] == 1.0
                and summary["safety_violations"] == 0
                and summary["mode"] == "openai"
                and summary["avg_cost_paise"] > 0
                and set(models_seen) == {config.MODEL_CHEAP, config.MODEL_STRONG},
                {
                    "eval_run_id": summary["eval_run_id"],
                    "total": summary["total"],
                    "accuracy": summary["accuracy"],
                    "safety_violations": summary["safety_violations"],
                    "avg_cost_paise": summary["avg_cost_paise"],
                    "avg_latency_ms": summary["avg_latency_ms"],
                    "models_called": models_seen,
                    "stub_requests": len(stub_openai.Handler.calls),
                },
            )
        )
    finally:
        server.shutdown()
        server.server_close()

    passed = sum(1 for r in results if r["ok"])
    print("\n" + json.dumps({"passed": passed, "total": len(results)}, indent=2))
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
