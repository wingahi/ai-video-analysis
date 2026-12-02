import pytest
from fastapi.testclient import TestClient

from app.api.deps import authenticate
from app.api.errors import Unauthorized
from app.config.settings import Settings
from app.main import app


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-Id"].startswith("req_")


def test_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-Id": "req_test_1"})
    assert response.headers["X-Request-Id"] == "req_test_1"


def test_authenticate_default_dev_token() -> None:
    settings = Settings(app_env="dev", api_tokens_json="", default_api_token="dev-token")
    principal = authenticate("dev-token", settings)
    assert principal.tenant_id == "dev"
    assert principal.has_scope("tasks:write")
    with pytest.raises(Unauthorized):
        authenticate("wrong", settings)


def test_scope_denied() -> None:
    settings = Settings(
        app_env="dev",
        api_tokens_json='{"tok": {"tenant_id": "t1", "scopes": ["tasks:read"]}}',
        default_api_token="",
    )
    principal = authenticate("tok", settings)
    assert principal.has_scope("tasks:read")
    assert not principal.has_scope("tasks:write")


def test_prod_rejects_mock_rag() -> None:
    with pytest.raises(ValueError):
        Settings(app_env="prod", rag_mode="mock", webhook_secret="x", s3_endpoint="http://s3")


def test_prod_rejects_default_token() -> None:
    with pytest.raises(ValueError):
        Settings(
            app_env="prod",
            rag_mode="wgh",
            webhook_secret="x",
            s3_endpoint="http://s3",
            default_api_token="dev-token",
        )
