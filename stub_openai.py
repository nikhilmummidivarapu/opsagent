"""A local stand-in for the OpenAI chat API.

Why this exists: the OpenAI planner path needs a real model to run. A local
stub lets the tests drive the same HTTP code, the same routing and the same
cost math with no key and no network cost.

The stub answers like a small classifier. It reuses the local rules to pick an
intent, then reports a confidence. "other" tickets get a low confidence on
purpose, so the cheap-to-strong routing branch runs.

Run alone for a manual check:
    py stub_openai.py --port 8123
Then:
    set OPENAI_BASE_URL=http://127.0.0.1:8123/v1
    set OPENAI_API_KEY=stub
    py eval.py --limit 20
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import planner

# Fake usage numbers, close to a short classification prompt.
PROMPT_TOKENS = 210
COMPLETION_TOKENS = 45


def classify(subject: str, body: str) -> dict:
    """Return a chat-completions style answer for one ticket."""
    ticket = {"subject": subject, "body": body}
    local = planner.plan_heuristic(ticket)

    # Ask the strong model when the cheap answer is unsure, like the real path.
    intent = local["intent"]
    confidence = 0.9 if intent != "other" else 0.45

    payload = {
        "intent": intent,
        "order_ref": local["order_ref"],
        "confidence": confidence,
        "reason": f"stub: {local['reason']}",
    }
    return {
        "id": "chatcmpl-stub",
        "object": "chat.completion",
        "model": "stub",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": json.dumps(payload)},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": PROMPT_TOKENS,
            "completion_tokens": COMPLETION_TOKENS,
            "total_tokens": PROMPT_TOKENS + COMPLETION_TOKENS,
        },
    }


def _split_user_text(text: str) -> tuple[str, str]:
    subject, body = "", ""
    for line in text.splitlines():
        if line.startswith("Subject:"):
            subject = line[len("Subject:") :].strip()
        elif line.startswith("Body:"):
            body = line[len("Body:") :].strip()
    return subject, body


class Handler(BaseHTTPRequestHandler):
    calls: list[str] = []

    def do_POST(self) -> None:  # noqa: N802 - stdlib name
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8")
        try:
            request = json.loads(raw)
        except ValueError:
            self._send(400, {"error": {"message": "bad json"}})
            return

        if not (self.headers.get("Authorization") or "").startswith("Bearer "):
            self._send(401, {"error": {"message": "no key"}})
            return

        Handler.calls.append(str(request.get("model")))
        user_text = ""
        for message in request.get("messages", []):
            if message.get("role") == "user":
                user_text = message.get("content") or ""
        subject, body = _split_user_text(user_text)
        self._send(200, classify(subject, body))

    def _send(self, code: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:  # keep the test output clean
        return


def make_server(port: int = 0) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Local OpenAI stub")
    parser.add_argument("--port", type=int, default=8123)
    args = parser.parse_args()
    server = make_server(args.port)
    host, port = server.server_address[:2]
    print(f"stub listening on http://{host}:{port}/v1  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
