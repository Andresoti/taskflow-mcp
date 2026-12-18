"""MCP server exposing TaskFlow projects and tasks as tools."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import sys
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from taskflow_mcp.client import TaskflowClient, TaskflowError
from taskflow_mcp.config import ConfigError, Settings, load_settings

# TaskFlow caps list pages at 100 items; the tools fetch every page.
PAGE_SIZE = 100

Item = dict[str, Any]
Status = Literal["pending", "in_progress", "done"]


def create_server(settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> MCPServer:
    """Build the server; `transport` lets tests replace the real API."""

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[TaskflowClient]:
        async with TaskflowClient(settings, transport=transport) as client:
            yield client

    server = MCPServer(
        "taskflow",
        instructions="Read and update the user's TaskFlow projects and tasks. Task status is pending, in_progress or done.",
        lifespan=lifespan,
    )

    @server.tool()
    async def list_projects(ctx: Context) -> list[Item]:
        """List all of the user's projects."""
        return await _fetch_all(ctx, "/projects")

    @server.tool()
    async def list_tasks(project_id: int, ctx: Context) -> list[Item]:
        """List all tasks of one project."""
        return await _fetch_all(ctx, f"/projects/{project_id}/tasks")

    @server.tool()
    async def get_task(project_id: int, task_id: int, ctx: Context) -> Item:
        """Get one task with its full description."""
        return await _call(ctx, "GET", f"/projects/{project_id}/tasks/{task_id}")

    @server.tool()
    async def create_task(
        project_id: int,
        title: str,
        ctx: Context,
        description: str | None = None,
        status: Status | None = None,
    ) -> Item:
        """Create a task in a project. Status defaults to pending."""
        payload: Item = {"title": title}
        # Send only what was given, so TaskFlow applies its own defaults.
        if description is not None:
            payload["description"] = description
        if status is not None:
            payload["status"] = status
        return await _call(ctx, "POST", f"/projects/{project_id}/tasks", json=payload)

    @server.tool()
    async def update_task_status(project_id: int, task_id: int, status: Status, ctx: Context) -> Item:
        """Change a task's status."""
        return await _call(ctx, "PATCH", f"/projects/{project_id}/tasks/{task_id}", json={"status": status})

    return server


async def _call(ctx: Context, method: str, path: str, **kwargs: Any) -> Any:
    """Run a request, turning API errors into messages the model can read."""
    client: TaskflowClient = ctx.request_context.lifespan_context
    try:
        return await client.request(method, path, **kwargs)
    except TaskflowError as error:
        # ToolError shows this message to the model; other exceptions would hide it.
        raise ToolError(str(error)) from None


async def _fetch_all(ctx: Context, path: str) -> list[Item]:
    """Follow limit/offset pages until the API returns a short page."""
    items: list[Item] = []
    while True:
        page = await _call(ctx, "GET", path, params={"limit": PAGE_SIZE, "offset": len(items)})
        items.extend(page)
        if len(page) < PAGE_SIZE:
            return items


def main() -> None:
    try:
        settings = load_settings()
    except ConfigError as error:
        sys.exit(f"taskflow-mcp: {error}")
    create_server(settings).run()
