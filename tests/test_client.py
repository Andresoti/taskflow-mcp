import httpx
import pytest

from taskflow_mcp.client import (
    ApiUnavailableError,
    AuthError,
    InvalidDataError,
    NotFoundError,
    TaskflowClient,
    TaskflowError,
)
from taskflow_mcp.config import Settings

SETTINGS = Settings(api_url="http://taskflow.test", email="tester@example.com", password="secret-password")


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeApi:
    """Fake TaskFlow API: hands out numbered tokens and replays queued responses."""

    def __init__(self, *responses: httpx.Response, login_status: int = 200) -> None:
        self.responses = list(responses)
        self.login_status = login_status
        self.logins = 0
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/auth/login":
            self.logins += 1
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"detail": "Incorrect email or password"})
            return httpx.Response(200, json={"access_token": f"token-{self.logins}", "token_type": "bearer"})
        return self.responses.pop(0)

    def client(self) -> TaskflowClient:
        return TaskflowClient(SETTINGS, transport=httpx.MockTransport(self))


@pytest.mark.anyio
async def test_logs_in_with_form_data_and_sends_bearer_token():
    api = FakeApi(httpx.Response(200, json=[{"id": 1}]))
    async with api.client() as client:
        assert await client.request("GET", "/projects") == [{"id": 1}]

    login, call = api.requests
    assert login.method == "POST"
    assert login.content == b"username=tester%40example.com&password=secret-password"
    assert call.headers["Authorization"] == "Bearer token-1"


@pytest.mark.anyio
async def test_reuses_token_across_requests():
    api = FakeApi(httpx.Response(200, json=[]), httpx.Response(200, json=[]))
    async with api.client() as client:
        await client.request("GET", "/projects")
        await client.request("GET", "/projects")
    assert api.logins == 1


@pytest.mark.anyio
async def test_logs_in_again_once_after_401():
    api = FakeApi(httpx.Response(401), httpx.Response(200, json={"id": 7}))
    async with api.client() as client:
        assert await client.request("GET", "/projects/7") == {"id": 7}
    assert api.logins == 2
    assert api.requests[-1].headers["Authorization"] == "Bearer token-2"


@pytest.mark.anyio
async def test_gives_up_after_second_401():
    api = FakeApi(httpx.Response(401), httpx.Response(401))
    async with api.client() as client:
        with pytest.raises(AuthError):
            await client.request("GET", "/projects")
    assert api.logins == 2


@pytest.mark.anyio
async def test_rejected_login_raises_auth_error_without_password():
    api = FakeApi(login_status=401)
    async with api.client() as client:
        with pytest.raises(AuthError, match="TASKFLOW_EMAIL") as error:
            await client.request("GET", "/projects")
    assert "secret-password" not in str(error.value)


@pytest.mark.anyio
async def test_404_raises_not_found():
    api = FakeApi(httpx.Response(404, json={"detail": "Project not found"}))
    async with api.client() as client:
        with pytest.raises(NotFoundError, match="Project not found"):
            await client.request("GET", "/projects/99")


@pytest.mark.anyio
async def test_422_lists_each_invalid_field():
    detail = [{"type": "missing", "loc": ["body", "title"], "msg": "Field required"}]
    api = FakeApi(httpx.Response(422, json={"detail": detail}))
    async with api.client() as client:
        with pytest.raises(InvalidDataError, match="body.title: Field required"):
            await client.request("POST", "/projects/1/tasks", json={})


@pytest.mark.anyio
async def test_other_status_raises_base_error_with_code():
    api = FakeApi(httpx.Response(500, text="boom"))
    async with api.client() as client:
        with pytest.raises(TaskflowError) as error:
            await client.request("GET", "/projects")
    assert error.value.status_code == 500


@pytest.mark.anyio
async def test_empty_body_returns_none():
    api = FakeApi(httpx.Response(204))
    async with api.client() as client:
        assert await client.request("DELETE", "/projects/1") is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("exception", "message"),
    [(httpx.ConnectError("refused"), "Could not connect"), (httpx.ReadTimeout("slow"), "timed out")],
)
async def test_network_failures_raise_api_unavailable(exception, message):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exception

    async with TaskflowClient(SETTINGS, transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ApiUnavailableError, match=message):
            await client.request("GET", "/projects")
