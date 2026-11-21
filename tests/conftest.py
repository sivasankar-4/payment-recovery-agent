import json

import pytest
from fastapi.testclient import TestClient

from app import database
from app.services.signature import compute_signature

SECRET = "test-secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Fresh database and known webhook secret for every test."""
    monkeypatch.setattr(database, "DATABASE", tmp_path / "test.db")
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("CLASSIFIER", "rules")  # tests must never call a real LLM
    database.create_tables()

    from app.main import app

    return TestClient(app)


def make_event(event_id="evt_1", email="a@example.com", status="failed",
               reason="INSUFFICIENT_FUNDS", message="I'll add money and pay now."):
    return {
        "event_id": event_id,
        "payment_id": f"pay_{event_id}",
        "status": status,
        "failure_reason": reason,
        "amount": 1000,
        "customer": {"name": "A", "email": email},
        "customer_message": message,
    }


def post_event(client, event, signature=None):
    body = json.dumps(event).encode()
    sig = compute_signature(body, SECRET) if signature is None else signature
    headers = {"Content-Type": "application/json"}
    if sig:
        headers["X-Webhook-Signature"] = sig
    return client.post("/webhooks/payment", content=body, headers=headers)
