from tests.conftest import make_event, post_event


def audit_rows(client):
    return client.get("/api/audit-logs").json()


def test_missing_signature_rejected(client):
    r = post_event(client, make_event(), signature="")
    assert r.status_code == 401


def test_wrong_signature_rejected(client):
    r = post_event(client, make_event(), signature="mock-signature")
    assert r.status_code == 401


def test_tampered_body_rejected(client):
    import json
    from app.services.signature import compute_signature
    from tests.conftest import SECRET

    original = json.dumps(make_event()).encode()
    sig = compute_signature(original, SECRET)
    tampered = original.replace(b"1000", b"9999")
    r = client.post("/webhooks/payment", content=tampered,
                    headers={"X-Webhook-Signature": sig, "Content-Type": "application/json"})
    assert r.status_code == 401


def test_invalid_payload_returns_422(client):
    r = post_event(client, {"event_id": "x"})
    assert r.status_code == 422


def test_ready_to_pay_gets_payment_link(client):
    r = post_event(client, make_event())
    assert r.status_code == 200
    assert r.json()["action"] == "SEND_PAYMENT_LINK"
    assert len(audit_rows(client)) == 1


def test_duplicate_event_is_not_processed_twice(client):
    post_event(client, make_event())
    r = post_event(client, make_event())
    assert r.json()["status"] == "already_processed"
    assert len(audit_rows(client)) == 1


def test_successful_payment_is_recorded_but_not_audited_as_a_decision(client):
    r = post_event(client, make_event(status="success", reason="NONE"))
    assert r.json()["status"] == "recorded"
    assert audit_rows(client) == []


def test_retry_limit_uses_real_history(client):
    # Same customer, third failure: two prior failures -> stop.
    post_event(client, make_event("e1", email="s@example.com"))
    post_event(client, make_event("e2", email="s@example.com"))
    r = post_event(client, make_event("e3", email="s@example.com"))
    assert r.json()["action"] == "NO_ACTION"
    assert r.json()["reason"] == "Retry limit reached."


def test_expired_card_routes_to_update_method(client):
    r = post_event(client, make_event(reason="CARD_EXPIRED", message="My card expired."))
    assert r.json()["action"] == "UPDATE_PAYMENT_METHOD"


def test_systemic_failure_pauses_everything(client):
    # 5 failures from 3+ different customers inside the window.
    emails = ["a@x.com", "b@x.com", "c@x.com", "a@x.com", "b@x.com"]
    for i, email in enumerate(emails):
        r = post_event(client, make_event(f"s{i}", email=email))
    assert r.json()["action"] == "PAUSE_AND_ESCALATE"


def test_unknown_message_goes_to_review(client):
    r = post_event(client, make_event(message="Something strange happened."))
    assert r.json()["action"] == "REVIEW"
