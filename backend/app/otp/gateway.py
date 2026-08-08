from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings


@dataclass(frozen=True)
class OtpGatewayError(Exception):
    kind: str
    code: str
    status_code: int | None = None
    details: Any | None = None

    def __str__(self) -> str:
        return f"OTP gateway {self.kind}: {self.code}"


class OtpGatewayClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        base_url: str,
        mock_mode: str = "",
    ) -> None:
        self.http_client = http_client
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Mock-Mode": mock_mode} if mock_mode else {}

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self.http_client.post(
                f"{self.base_url}{path}",
                json=payload,
                headers=self.headers,
            )
        except httpx.TimeoutException as exc:
            raise OtpGatewayError("timeout", "OTP_GATEWAY_TIMEOUT") from exc
        except httpx.RequestError as exc:
            raise OtpGatewayError("unavailable", "OTP_GATEWAY_UNAVAILABLE") from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise OtpGatewayError(
                "invalid_response",
                "OTP_GATEWAY_INVALID_RESPONSE",
                status_code=response.status_code,
            ) from exc

        if response.is_error:
            raise OtpGatewayError(
                "response",
                str(body.get("error", "OTP_GATEWAY_ERROR")),
                status_code=response.status_code,
                details=body,
            )
        if not isinstance(body, dict):
            raise OtpGatewayError("invalid_response", "OTP_GATEWAY_INVALID_RESPONSE")
        return body

    async def send_otp(self, phone: str, ref: str) -> None:
        body = await self._post("/otp/send", {"phone": phone, "ref": ref})
        if body.get("ref") != ref or body.get("status") != "PENDING":
            raise OtpGatewayError(
                "invalid_response",
                "OTP_GATEWAY_INVALID_RESPONSE",
                details=body,
            )

    async def verify_otp(self, ref: str, code: str) -> None:
        body = await self._post("/otp/verify", {"ref": ref, "code": code})
        if body.get("verified") is not True or body.get("ref") != ref:
            raise OtpGatewayError(
                "invalid_response",
                "OTP_GATEWAY_INVALID_RESPONSE",
                details=body,
            )


async def get_otp_gateway_client() -> AsyncIterator[OtpGatewayClient]:
    settings = get_settings()
    timeout = httpx.Timeout(
        connect=settings.gateway_connect_timeout_seconds,
        read=settings.gateway_read_timeout_seconds,
        write=settings.gateway_read_timeout_seconds,
        pool=settings.gateway_connect_timeout_seconds,
    )
    async with httpx.AsyncClient(timeout=timeout) as http_client:
        yield OtpGatewayClient(
            http_client=http_client,
            base_url=settings.gateway_url,
            mock_mode=settings.gateway_mock_mode,
        )
