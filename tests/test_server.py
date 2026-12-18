import httpx
from mcp import Client
import pytest

from taskflow_mcp.config import Settings
from taskflow_mcp.server import PAGE_SIZE, create_server

SETTINGS = Settings(api_url="http://taskflow.test", email="tester@example.com", password="secret-password")


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeApi:
    """Fake TaskFlow API that serves fixed responses by path and records calls."""

    def __init__(self, routes: dict[str, httpx.Response | list[httpx.Response]]) -> None:
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={"access_token": "token", "token_type": "bearer"})
        self.requests.append(request)
        route = self.routes[request.url.path]
        return route.pop(0) if isinstance(route, list) else route

    def client(self) -> Client:
        return Client(create_server(SETTINGS, transport=httpx.MockTransport(self)))


def projects(start: int, count: int) -> list[dict]:
    return [{"id": i, "name": f"Project {i}"} for i in range(start, start + count)]


@pytest.mark.anyio
async def test_exposes_only_read_tools():
    async with FakeApi({}).client() as client:
        tools = await client.list_tools()
    assert sorted(tool.name for tool in tools.tools) == ["get_task", "list_projects", "list_tasks"]


@pytest.mark.anyio
async def test_list_projects_follows_every_page():
    api = FakeApi({"/projects": [
        httpx.Response(200, json=projects(1, PAGE_SIZE)),
        httpx.Response(200, json=projects(PAGE_SIZE + 1, 1)),
    ]})
    async with api.client() as client:
        result = await client.call_tool("list_projects", {})

    assert not result.is_error
    assert len(result.structured_content["result"]) == PAGE_SIZE + 1
    assert [request.url.params["offset"] for request in api.requests] == ["0", str(PAGE_SIZE)]
    assert all(request.url.params["limit"] == str(PAGE_SIZE) for request in api.requests)


@pytest.mark.anyio
async def test_list_tasks_uses_project_path():
    tasks = [{"id": 3, "title": "Write tests", "status": "pending"}]
    api = FakeApi({"/projects/5/tasks": httpx.Response(200, json=tasks)})
    async with api.client() as client:
        result = await client.call_tool("list_tasks", {"project_id": 5})
    assert result.structured_content["result"] == tasks


@pytest.mark.anyio
async def test_get_task_returns_one_task():
    task = {"id": 3, "title": "Write tests", "description": "Cover the client", "status": "in_progress"}
    api = FakeApi({"/projects/5/tasks/3": httpx.Response(200, json=task)})
    async with api.client() as client:
        result = await client.call_tool("get_task", {"project_id": 5, "task_id": 3})
    assert result.structured_content == task


@pytest.mark.anyio
async def test_api_errors_reach_the_model_as_tool_errors():
    api = FakeApi({"/projects/9/tasks/1": httpx.Response(404, json={"detail": "Project not found"})})
    async with api.client() as client:
        result = await client.call_tool("get_task", {"project_id": 9, "task_id": 1})
    assert result.is_error
    assert "Not found: Project not found" in result.content[0].text
