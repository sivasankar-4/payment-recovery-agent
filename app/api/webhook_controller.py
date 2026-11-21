import json

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import ValidationError

from app.models.payment_event import PaymentEvent
from app.services.signature import verify_signature
from app.services.webhook import handle_payment_event

router = APIRouter()


@router.post("/webhooks/payment")
async def payment_webhook(
    request: Request,
    x_webhook_signature: str | None = Header(default=None),
):
    # The signature covers the exact bytes received, so verify before parsing.
    raw_body = await request.body()

    if not verify_signature(raw_body, x_webhook_signature):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        event = PaymentEvent.model_validate_json(raw_body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=json.loads(exc.json()))

    return handle_payment_event(event)
