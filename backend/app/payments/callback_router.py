import hashlib
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import ApiError
from app.config import get_settings
from app.db import get_session
from app.payments.callback_schemas import PaymentCallbackPayload, PaymentCallbackResponse
from app.payments.callback_service import process_payment_callback

router = APIRouter(prefix="/api/v1/payments", tags=["payment-callbacks"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("/callback", response_model=PaymentCallbackResponse)
async def payment_callback(
    request: Request,
    payload: PaymentCallbackPayload,
    session: SessionDependency,
    signature: Annotated[str | None, Header(alias="X-Signature")] = None,
    gateway_event: Annotated[str | None, Header(alias="X-Gateway-Event")] = None,
) -> PaymentCallbackResponse:
    raw_body = await request.body()
    expected_signature = hmac.new(
        get_settings().gateway_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    if signature is None or not hmac.compare_digest(signature, expected_signature):
        raise ApiError(
            401,
            "INVALID_GATEWAY_SIGNATURE",
            "The payment callback signature is missing or invalid.",
        )
    if gateway_event is not None and gateway_event != payload.event_id:
        raise ApiError(
            400,
            "GATEWAY_EVENT_MISMATCH",
            "The gateway event header does not match the callback event ID.",
        )
    return await process_payment_callback(session, payload)
