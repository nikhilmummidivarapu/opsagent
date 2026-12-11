"""HTTP checks: pages load, stats are complete, errors are clean, output is escaped."""

from __future__ import annotations

from app import config, db, tools


def test_dashboard_and_admin_pages_load(client):
    for path in ("/", "/admin", "/admin/tickets/TK-1001"):
        response = client.get(path)
        assert response.status_code == 200
        assert "<!doctype html>" in response.text


def test_static_asset_is_served(client):
    response = client.get("/static/app.js")
    assert response.status_code == 200
    assert "appMode" in response.text


def test_stats_expose_the_auto_limit(client):
    response = client.get("/api/stats")
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "heuristic"
    assert data["auto_limit_paise"] == config.REFUND_POLICY["auto_refund_max_paise"]


def test_unknown_run_is_404(client):
    assert client.get("/api/runs/RUN-NOPE").status_code == 404


def test_short_ticket_id_is_422(client):
    assert client.post("/api/runs", json={"ticket_id": "x"}).status_code == 422


def test_ticket_subject_is_html_escaped(client):
    payload = "<script>alert('xss')</script>"
    db.execute(
        "INSERT INTO ticket (id, customer_id, subject, body, channel, priority, status, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        ("TK-XSS", "CUS-0000", payload, "body", "email", "normal", "open", tools.now_iso()),
    )
    page = client.get("/admin").text
    assert payload not in page
    assert "&lt;script&gt;" in page
