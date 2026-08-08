from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class ChargeAccepted:
    payment_id: str
    status: str


@dataclass(frozen=True)
class RefundAccepted:
    payment_id: str
    status: str


@dataclass(frozen=True)
class PaymentGatewayError(Exception):
    code: str
    retryable: bool
    status_code: int | None = None
    details: Any | None = None

    def __str__(self) -> str:
        return self.code


class PaymentGatewayClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        base_url: str,
        callback_url: str,
        mock_mode: str = "",
        mock_force: str = "",
    ) -> None:
        self.http_client = http_client
        self.base_url = base_url.rstrip("/")
        self.callback_url = callback_url
        self.mock_mode = mock_mode
        self.mock_force = mock_force

    def _headers(self, idempotency_key: str) -> dict[str, str]:
        headers = {"Idempotency-Key": idempotency_key}
        if self.mock_mode:
            headers["X-Mock-Mode"] = self.mock_mode
        if self.mock_force:
            headers["X-Mock-Force"] = self.mock_force
        return headers

    async def charge(
        self,
        *,
        amount_minor: int,
        currency: str,
        booking_ref: str,
        payment_ref: str,
    ) -> ChargeAccepted:
        try:
            response = await self.http_client.post(
                f"{self.base_url}/charge",
                json={
                    "amount": amount_minor,
                    "currency": currency,
                    "booking_ref": booking_ref,
                    "callback_url": self.callback_url,
                },
                headers=self._headers(payment_ref),
            )
        except httpx.TimeoutException as exc:
            raise PaymentGatewayError("CHARGE_TIMEOUT", retryable=True) from exc
        except httpx.RequestError as exc:
            raise PaymentGatewayError("GATEWAY_UNAVAILABLE", retryable=True) from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise PaymentGatewayError(
                "INVALID_GATEWAY_RESPONSE",
                retryable=response.status_code >= 500,
                status_code=response.status_code,
            ) from exc

        if response.is_error:
            raise PaymentGatewayError(
                str(body.get("error", "GATEWAY_ERROR")),
                retryable=response.status_code >= 500,
                status_code=response.status_code,
                details=body,
            )
        payment_id = body.get("payment_id")
        status = body.get("status")
        if not isinstance(payment_id, str) or status != "PENDING":
            raise PaymentGatewayError(
                "INVALID_GATEWAY_RESPONSE",
                retryable=False,
                status_code=response.status_code,
                details=body,
            )
        return ChargeAccepted(payment_id=payment_id, status=status)

    async def refund(self, *, payment_id: str, payment_ref: str) -> RefundAccepted:
        try:
            response = await self.http_client.post(
                f"{self.base_url}/refund",
                json={"payment_id": payment_id},
                headers=self._headers(f"refund-{payment_ref}"),
            )
        except httpx.TimeoutException as exc:
            raise PaymentGatewayError("REFUND_TIMEOUT", retryable=True) from exc
        except httpx.RequestError as exc:
            raise PaymentGatewayError("GATEWAY_UNAVAILABLE", retryable=True) from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise PaymentGatewayError(
                "INVALID_GATEWAY_RESPONSE",
                retryable=response.status_code >= 500,
                status_code=response.status_code,
            ) from exc

        if response.status_code == 409 and body.get("current_status") == "REFUNDED":
            return RefundAccepted(payment_id=payment_id, status="REFUNDED")
        if response.is_error:
            raise PaymentGatewayError(
                str(body.get("error", "GATEWAY_ERROR")),
                retryable=response.status_code >= 500,
                status_code=response.status_code,
                details=body,
            )
        response_payment_id = body.get("payment_id", payment_id)
        status = body.get("status")
        if response_payment_id != payment_id or status != "PENDING":
            raise PaymentGatewayError(
                "INVALID_GATEWAY_RESPONSE",
                retryable=False,
                status_code=response.status_code,
                details=body,
            )
        return RefundAccepted(payment_id=response_payment_id, status=status)
