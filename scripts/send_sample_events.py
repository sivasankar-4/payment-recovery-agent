"""Send sample payment events to a running server, signed with WEBHOOK_SECRET.

Usage:  python scripts/send_sample_events.py
"""
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.signature import compute_signature  # noqa: E402

load_dotenv()

URL = os.getenv("WEBHOOK_URL", "http://127.0.0.1:8000/webhooks/payment")
SECRET = os.environ["WEBHOOK_SECRET"]


def customer(name):
    return {"name": name, "email": f"{name.lower()}@example.com"}


EVENTS = [
    {"event_id": "evt_normal_001", "payment_id": "pay_normal_001", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 2000, "customer": customer("Siva"),
     "customer_message": "I'll add money and pay now."},
    {"event_id": "evt_normal_002", "payment_id": "pay_normal_002", "status": "success",
     "failure_reason": "NONE", "amount": 1500, "customer": customer("Priya")},
    {"event_id": "evt_normal_004", "payment_id": "pay_normal_004", "status": "failed",
     "failure_reason": "CARD_EXPIRED", "amount": 2500, "customer": customer("Kiran"),
     "customer_message": "My card expired."},
    {"event_id": "evt_repeat_001", "payment_id": "pay_repeat_001", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 2500, "customer": customer("Siva"),
     "customer_message": "I can pay next Monday."},
    {"event_id": "evt_repeat_002", "payment_id": "pay_repeat_002", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 1800, "customer": customer("Siva"),
     "customer_message": "I can pay tomorrow."},
]

for event in EVENTS:
    body = json.dumps(event).encode()
    response = requests.post(
        URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": compute_signature(body, SECRET),
        },
    )
    print(event["event_id"], response.status_code, response.text)
