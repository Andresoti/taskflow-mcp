"""End-to-end check: drive the real MCP server over stdio against a live TaskFlow API.

Run through e2e/run.sh, which starts an isolated TaskFlow stack and cleans it up.
With --api-down it only checks the error shown when the API is unreachable.
"""

import os
import secrets
import sys

import anyio
import httpx
from mcp import Client, StdioServerParameters

API_URL = os.environ.get("E2E_API_URL", "http://127.0.0.1:8001")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
failures: list[str] = []


def check(label: str, ok: bool, shown: object) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}\n      -> {shown}")
    if not ok:
        failures.append(label)


def server_params(email: str, password: str) -> StdioServerParameters:
    # Launched the same way the README tells Claude to launch it.
    env = {"PATH": os.environ["PATH"], "TASKFLOW_API_URL": API_URL, "TASKFLOW_EMAIL": email, "TASKFLOW_PASSWORD": password}
    return StdioServerParameters(command="uv", args=["--directory", REPO, "run", "taskflow-mcp"], env=env)


def text(result) -> str:
    return result.content[0].text if result.content else ""


def setup_test_user() -> tuple[str, str, int]:
    """Register a throwaway user and one project over plain HTTP (no MCP tool creates projects)."""
    email = f"mcp-e2e-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(18)
    with httpx.Client(base_url=API_URL, timeout=10) as http:
        http.post("/auth/register", json={"email": email, "password": password}).raise_for_status()
        token = http.post("/auth/login", data={"username": email, "password": password}).raise_for_status().json()["access_token"]
        project = http.post("/projects", json={"name": "MCP e2e project"}, headers={"Authorization": f"Bearer {token}"})
        project.raise_for_status()
    print(f"Setup: test user {email}, project id {project.json()['id']}\n")
    return email, password, project.json()["id"]


def revoke_all_tokens(email: str, password: str) -> None:
    """Log out with a fresh token: TaskFlow then rejects every token issued so far."""
    with httpx.Client(base_url=API_URL, timeout=10) as http:
        token = http.post("/auth/login", data={"username": email, "password": password}).raise_for_status().json()["access_token"]
        http.post("/auth/logout", headers={"Authorization": f"Bearer {token}"}).raise_for_status()


async def run_live() -> None:
    email, password, project_id = setup_test_user()
    async with Client(server_params(email, password)) as client:
        names = [tool.name for tool in (await client.list_tools()).tools]
        check("list_tools shows the 5 tools", len(names) == 5, names)

        result = await client.call_tool("list_projects", {})
        projects = result.structured_content["result"]
        check("list_projects returns the project", [p["id"] for p in projects] == [project_id], projects)

        result = await client.call_tool("create_task", {"project_id": project_id, "title": "Write the e2e test"})
        first = result.structured_content
        check("create_task with title only defaults to pending", first.get("status") == "pending", first)

        args = {"project_id": project_id, "title": "Review README", "description": "Check setup steps", "status": "in_progress"}
        result = await client.call_tool("create_task", args)
        second = result.structured_content
        check("create_task with description and status", second.get("status") == "in_progress", second)

        result = await client.call_tool("list_tasks", {"project_id": project_id})
        titles = [t["title"] for t in result.structured_content["result"]]
        check("list_tasks returns both tasks", titles == ["Write the e2e test", "Review README"], titles)

        result = await client.call_tool("get_task", {"project_id": project_id, "task_id": second["id"]})
        check("get_task returns the description", result.structured_content.get("description") == "Check setup steps", result.structured_content)

        args = {"project_id": project_id, "task_id": first["id"], "status": "done"}
        result = await client.call_tool("update_task_status", args)
        check("update_task_status sets done", result.structured_content.get("status") == "done", result.structured_content)

        result = await client.call_tool("get_task", {"project_id": project_id, "task_id": first["id"]})
        task = result.structured_content
        check("status change persisted, title kept", task.get("status") == "done" and task.get("title") == "Write the e2e test", task)

        result = await client.call_tool("get_task", {"project_id": project_id, "task_id": 999999})
        check("missing task -> Not found", result.is_error and "Not found" in text(result), text(result))

        result = await client.call_tool("create_task", {"project_id": project_id, "title": "x" * 201})
        check("201-char title -> Invalid data", result.is_error and "Invalid data" in text(result), text(result))

        args = {"project_id": project_id, "task_id": first["id"], "status": "blocked"}
        result = await client.call_tool("update_task_status", args)
        check("unknown status rejected by the schema", result.is_error, text(result)[:160])

        revoke_all_tokens(email, password)
        result = await client.call_tool("list_tasks", {"project_id": project_id})
        check("after logout revokes the token, the server logs in again", not result.is_error, f"{len(result.structured_content['result'])} tasks")


async def run_api_down() -> None:
    async with Client(server_params("nobody@example.com", "unused")) as client:
        result = await client.call_tool("list_projects", {})
        check("API stopped -> Could not connect", result.is_error and "Could not connect" in text(result), text(result))


if __name__ == "__main__":
    anyio.run(run_api_down if "--api-down" in sys.argv else run_live)
    print(f"\n{'All checks passed' if not failures else f'{len(failures)} check(s) failed: {failures}'}")
    sys.exit(1 if failures else 0)
