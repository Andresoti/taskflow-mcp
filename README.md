# TaskFlow MCP

[![CI](https://github.com/Andresoti/taskflow-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Andresoti/taskflow-mcp/actions/workflows/ci.yml)

An [MCP](https://modelcontextprotocol.io) server that lets Claude read and update your
[TaskFlow API](https://github.com/Andresoti/taskflow-api) projects and tasks. It runs over
stdio and talks to TaskFlow only over HTTP.

## Tools

| Tool | What it does | TaskFlow call |
| --- | --- | --- |
| `list_projects()` | Lists all your projects | `GET /projects` |
| `list_tasks(project_id)` | Lists all tasks of a project | `GET /projects/{id}/tasks` |
| `get_task(project_id, task_id)` | Gets one task with its description | `GET /projects/{id}/tasks/{id}` |
| `create_task(project_id, title, description?, status?)` | Creates a task (status defaults to `pending`) | `POST /projects/{id}/tasks` |
| `update_task_status(project_id, task_id, status)` | Changes a task's status | `PATCH /projects/{id}/tasks/{id}` |

Status is one of `pending`, `in_progress` or `done`. List tools fetch every page, so
nothing is cut off.

## Requirements

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- A running TaskFlow API and a **dedicated test user** in it (never your personal account)

## Setup

```bash
git clone https://github.com/Andresoti/taskflow-mcp.git
cd taskflow-mcp
uv sync --locked
cp .env.example .env   # then fill in the values
```

| Variable | Meaning |
| --- | --- |
| `TASKFLOW_API_URL` | Base URL of the TaskFlow API, e.g. `http://127.0.0.1:8000` |
| `TASKFLOW_EMAIL` | Email of the test user |
| `TASKFLOW_PASSWORD` | Password of the test user |

The server reads these from its environment; it does not load `.env` by itself, so the
commands below pass it with `uv run --env-file .env`. `.env` is git-ignored: never commit it.

The server logs in on the first call, keeps the token in memory only, and logs in again
once if the token expires (401).

## Connect it to Claude

### Claude Code

```bash
claude mcp add taskflow -- uv --directory /absolute/path/to/taskflow-mcp run --env-file .env taskflow-mcp
```

Check it with `claude mcp list`, or `/mcp` inside a session.

### Claude Desktop

Add this to `claude_desktop_config.json` and restart the app:

```json
{
  "mcpServers": {
    "taskflow": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/taskflow-mcp", "run", "--env-file", ".env", "taskflow-mcp"]
    }
  }
}
```

Use the absolute path to the repo: Claude starts the server from another folder.

## Errors

API failures come back to Claude as readable tool errors:

| Case | Message starts with |
| --- | --- |
| Wrong credentials | `Login failed: check TASKFLOW_EMAIL and TASKFLOW_PASSWORD` |
| Token rejected even after logging in again (401) | `Token expired or invalid` |
| Project or task does not exist (404) | `Not found:` |
| Invalid data, e.g. a title over 200 characters (422) | `Invalid data:` with each field |
| API down or too slow (10 s timeout) | `Could not connect to the TaskFlow API` / `TaskFlow API timed out` |
| Anything else (e.g. 429, 500) | `TaskFlow API error <code>:` |

If a variable is missing, the server exits at startup naming it.

## Development

```bash
uv run pytest
```

Tests use a fake TaskFlow API (`httpx.MockTransport`) and an in-memory MCP client, so they
need no network or database.

```
src/taskflow_mcp/
  config.py   # environment variables
  client.py   # HTTP client: login, retry on 401, error mapping
  server.py   # MCP server and its five tools
tests/        # one test file per module
```
