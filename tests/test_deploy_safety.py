from tests.conftest import make_event, post_event


def test_payments_mask_customer_identity(client):
    post_event(client, make_event(email="real.person@example.com"))
    rows = client.get("/api/payments").json()
    assert rows[0]["customer_email"] == "***@example.com"
    assert rows[0]["customer_name"] == "A***"
    assert "real.person" not in str(rows)


def test_health_ok(client):
    assert client.get("/health").status_code == 200


def test_rate_limit_returns_429(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "RATE_LIMIT_PER_MINUTE", 3)
    main._hits.clear()
    codes = [client.get("/api/payments").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200]
    assert 429 in codes[3:]
    main._hits.clear()


def test_seed_demo_data_only_when_empty(client):
    from app.seed import DEMO_EVENTS, seed_demo_data

    assert seed_demo_data() == len(DEMO_EVENTS)
    assert seed_demo_data() == 0  # second run: not empty, no duplicates
    rows = client.get("/api/payments").json()
    assert len(rows) == len(DEMO_EVENTS)
    assert all(r["customer_email"].startswith("***@") for r in rows)


def test_rate_limit_uses_cf_connecting_ip_not_forwarded_for(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "RATE_LIMIT_PER_MINUTE", 2)
    main._hits.clear()
    # Same visitor (CF-Connecting-IP), rotating forged X-Forwarded-For:
    # still one bucket, so the limit cannot be evaded by forging XFF.
    codes = [
        client.get(
            "/api/payments",
            headers={"CF-Connecting-IP": "203.0.113.1", "X-Forwarded-For": f"198.51.100.{i}"},
        ).status_code
        for i in range(3)
    ]
    assert codes[:2] == [200, 200] and codes[2] == 429
    # A different visitor behind the same proxy gets their own bucket.
    other = {"CF-Connecting-IP": "203.0.113.2"}
    assert client.get("/api/payments", headers=other).status_code == 200
