import uuid

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.main import app

pytestmark = pytest.mark.asyncio(loop_scope="session")


def assert_error_envelope(response: Response, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str)
    assert body["error"]["message"]


async def test_framework_404_and_405_use_the_standard_error_envelope() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing_route = await client.get("/api/v1/not-a-route")
        wrong_method = await client.post("/health")

    assert_error_envelope(missing_route, 404, "NOT_FOUND")
    assert_error_envelope(wrong_method, 405, "METHOD_NOT_ALLOWED")
    assert wrong_method.headers["allow"] == "GET"


async def test_resource_404_and_validation_422_use_the_standard_error_envelope() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        missing_movie = await client.get(f"/api/v1/movies/{uuid.uuid4()}/showtimes")
        invalid_path = await client.get("/api/v1/movies/not-a-uuid/showtimes")
        forbidden_price = await client.post(
            f"/api/v1/showtimes/{uuid.uuid4()}/holds",
            json={"seat_id": str(uuid.uuid4()), "price_minor": 1},
        )

    assert_error_envelope(missing_movie, 404, "MOVIE_NOT_FOUND")
    assert_error_envelope(invalid_path, 422, "VALIDATION_ERROR")
    assert isinstance(invalid_path.json()["error"]["details"], list)
    assert_error_envelope(forbidden_price, 422, "VALIDATION_ERROR")
