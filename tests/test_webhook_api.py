import json
from app import database
from app.services.signature import compute_signature
from tests.conftest import SECRET, make_event, post_event


def audit_rows(client):
    return client.get("/api/audit-logs").json()


def test_missing_signature_rejected(client):
    r = post_event(client, make_event(), signature="")
    assert r.status_code == 401


def test_wrong_signature_rejected(client):
    r = post_event(client, make_event(), signature="mock-signature")
    assert r.status_code == 401


def test_tampered_body_rejected(client):
    original = json.dumps(make_event()).encode()
    sig = compute_signature(original, SECRET)
    tampered = original.replace(b"1000", b"9999")
    r = client.post(
        "/webhooks/payment",
        content=tampered,
        headers={"X-Webhook-Signature": sig, "Content-Type": "application/json"},
    )
    assert r.status_code == 401


def test_invalid_payload_returns_422(client):
    r = post_event(client, {"event_id": "x"})
    assert r.status_code == 422


def test_ready_to_pay_gets_payment_link(client):
    r = post_event(client, make_event())
    assert r.status_code == 200
    assert r.json()["action"] == "SEND_PAYMENT_LINK"
    logs = audit_rows(client)
    assert len(logs) == 1
    assert logs[0]["recovery_score"] == 0.0
    assert logs[0]["retry_count"] == 0


def test_duplicate_event_is_not_processed_twice(client):
    post_event(client, make_event())
    r = post_event(client, make_event())
    assert r.json()["status"] == "already_processed"
    assert len(audit_rows(client)) == 1


def test_successful_payment_is_recorded_but_not_audited_as_a_decision(client):
    r = post_event(client, make_event(status="success", reason="NONE"))
    assert r.json()["status"] == "recorded"
    assert audit_rows(client) == []


def test_three_failures_scenario_reaches_contact_limit(client):
    # Scenario: 3 failures for same customer giving
    # SEND_PAYMENT_LINK, SCHEDULE_PAYMENT_REMINDER, then NO_ACTION ("Contact limit reached.")
    r1 = post_event(
        client,
        make_event("e1", email="s@example.com", message="I'll add money and pay now."),
    )
    assert r1.json()["action"] == "SEND_PAYMENT_LINK"

    r2 = post_event(
        client,
        make_event("e2", email="s@example.com", message="I can pay next Wednesday."),
    )
    assert r2.json()["action"] == "SCHEDULE_PAYMENT_REMINDER"

    r3 = post_event(
        client,
        make_event("e3", email="s@example.com", message="I'll add money and pay now."),
    )
    assert r3.json()["action"] == "NO_ACTION"
    assert r3.json()["reason"] == "Contact limit reached."


def test_contact_window_ignores_contacts_older_than_30_days(client):
    # Insert 2 contacts from 40 days ago directly into DB
    conn = database.get_connection()
    conn.execute(
        """
        INSERT INTO payment_events (event_id, payment_id, status, failure_reason, amount, customer_name, customer_email, received_at)
        VALUES ('old_e1', 'old_p1', 'failed', 'INSUFFICIENT_FUNDS', 1000, 'Old', 'old@example.com', datetime('now', '-40 days'))
    """
    )
    conn.execute(
        """
        INSERT INTO audit_logs (event_id, payment_id, intent, confidence, recovery_score, systemic, retry_count, action, reason, created_at)
        VALUES ('old_e1', 'old_p1', 'READY_TO_PAY', 0.95, 0.0, 0, 0, 'SEND_PAYMENT_LINK', 'Customer is ready to pay.', datetime('now', '-40 days'))
    """
    )
    conn.execute(
        """
        INSERT INTO payment_events (event_id, payment_id, status, failure_reason, amount, customer_name, customer_email, received_at)
        VALUES ('old_e2', 'old_p2', 'failed', 'INSUFFICIENT_FUNDS', 1000, 'Old', 'old@example.com', datetime('now', '-40 days'))
    """
    )
    conn.execute(
        """
        INSERT INTO audit_logs (event_id, payment_id, intent, confidence, recovery_score, systemic, retry_count, action, reason, created_at)
        VALUES ('old_e2', 'old_p2', 'READY_TO_PAY', 0.95, 0.0, 0, 1, 'SEND_PAYMENT_LINK', 'Customer is ready to pay.', datetime('now', '-40 days'))
    """
    )
    conn.commit()
    conn.close()

    # Now a new event for old@example.com should NOT be blocked by contact limit
    r = post_event(
        client,
        make_event("new_e", email="old@example.com", message="I'll add money and pay now."),
    )
    assert r.json()["action"] == "SEND_PAYMENT_LINK"


def test_retry_payment_counts_as_silent_retry_not_contact(client):
    # Temporary failure without message triggers RETRY_PAYMENT
    r1 = post_event(
        client,
        make_event(
            "t1",
            email="retry@example.com",
            reason="TEMPORARY_FAILURE",
            message="",
        ),
    )
    assert r1.json()["action"] == "RETRY_PAYMENT"

    # Silent retries: 1, contacts: 0
    assert database.count_recent_silent_retries("retry@example.com", 30) == 1
    assert database.count_recent_contacts("retry@example.com", 30) == 0

    # Second temporary failure without message
    r2 = post_event(
        client,
        make_event(
            "t2",
            email="retry@example.com",
            reason="TEMPORARY_FAILURE",
            message="",
        ),
    )
    assert r2.json()["action"] == "RETRY_PAYMENT"
    assert database.count_recent_silent_retries("retry@example.com", 30) == 2
    assert database.count_recent_contacts("retry@example.com", 30) == 0

    # Third temporary failure falls through silent retries (< 2 limit)
    # Without message, confidence is 0.0, so it goes to REVIEW
    r3 = post_event(
        client,
        make_event(
            "t3",
            email="retry@example.com",
            reason="TEMPORARY_FAILURE",
            message="",
        ),
    )
    assert r3.json()["action"] == "REVIEW"
    # Silent retries still 2, contacts still 0 (REVIEW is not in CONTACT_ACTIONS)
    assert database.count_recent_contacts("retry@example.com", 30) == 0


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
