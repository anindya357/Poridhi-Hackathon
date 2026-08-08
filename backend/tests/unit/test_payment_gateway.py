import json

import httpx
import pytest

from app.payments.gateway import PaymentGatewayClient, PaymentGatewayError


@pytest.mark.asyncio
async def test_charge_uses_internal_callback_and_idempotency_key() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/charge"
        assert request.headers["Idempotency-Key"] == "pmt_internal_123"
        assert request.headers["X-Mock-Mode"] == "deterministic"
        payload = json.loads(request.content)
        assert payload == {
            "amount": 45000,
            "currency": "BDT",
            "booking_ref": "bk_internal_123",
            "callback_url": "http://host.docker.internal:8000/api/v1/payments/callback",
        }
        return httpx.Response(202, json={"payment_id": "pay_123", "status": "PENDING"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        gateway = PaymentGatewayClient(
            http_client=http_client,
            base_url="http://gateway:9000",
            callback_url="http://host.docker.internal:8000/api/v1/payments/callback",
            mock_mode="deterministic",
        )
        accepted = await gateway.charge(
            amount_minor=45000,
            currency="BDT",
            booking_ref="bk_internal_123",
            payment_ref="pmt_internal_123",
        )
    assert accepted.payment_id == "pay_123"
    assert accepted.status == "PENDING"


@pytest.mark.asyncio
async def test_charge_transport_timeout_is_retryable() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("forced timeout", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        gateway = PaymentGatewayClient(
            http_client=http_client,
            base_url="http://gateway:9000",
            callback_url="http://backend:8000/api/v1/payments/callback",
        )
        with pytest.raises(PaymentGatewayError) as error:
            await gateway.charge(
                amount_minor=45000,
                currency="BDT",
                booking_ref="bk_timeout",
                payment_ref="pmt_timeout",
            )
    assert error.value.code == "CHARGE_TIMEOUT"
    assert error.value.retryable


@pytest.mark.asyncio
async def test_refund_accepts_documented_response_without_payment_id() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/refund"
        assert request.headers["Idempotency-Key"] == "refund-pmt_123"
        assert json.loads(request.content) == {"payment_id": "pay_123"}
        return httpx.Response(202, json={"status": "PENDING"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        gateway = PaymentGatewayClient(
            http_client=http_client,
            base_url="http://gateway:9000",
            callback_url="http://backend:8000/api/v1/payments/callback",
        )
        accepted = await gateway.refund(payment_id="pay_123", payment_ref="pmt_123")
    assert calls == 1
    assert accepted.payment_id == "pay_123"
    assert accepted.status == "PENDING"
