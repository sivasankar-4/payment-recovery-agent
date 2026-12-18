from fastapi import APIRouter

from app.database import get_payment_events

router = APIRouter()


def _mask_name(name: str) -> str:
    return (name[:1] + "***") if name else "***"


def _mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    return "***@" + email.rsplit("@", 1)[1]


@router.get("/api/payments")
def get_payments():
    """Public demo view: customer name/email are always masked."""
    rows = get_payment_events()

    return [
        {
            "event_id": row[0],
            "payment_id": row[1],
            "status": row[2],
            "failure_reason": row[3],
            "amount": row[4],
            "customer_name": _mask_name(row[5]),
            "customer_email": _mask_email(row[6]),
            "received_at": row[7],
        }
        for row in rows
    ]
