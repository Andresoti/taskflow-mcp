"""Async HTTP client for the TaskFlow API with automatic login."""

from typing import Any

import httpx

from taskflow_mcp.config import Settings

DEFAULT_TIMEOUT = 10.0


class TaskflowError(Exception):
    """Base error for any failed call to the TaskFlow API."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthError(TaskflowError):
    """401: the token is expired or invalid, or the login was rejected."""


class NotFoundError(TaskflowError):
    """404: the project or task does not exist (or belongs to another user)."""


class InvalidDataError(TaskflowError):
    """422: the API rejected the data that was sent."""


class ApiUnavailableError(TaskflowError):
    """The API could not be reached: connection refused or timeout."""


class TaskflowClient:
    """Sends authenticated requests, logging in on first use and once more on 401."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._http = httpx.AsyncClient(base_url=settings.api_url, timeout=DEFAULT_TIMEOUT, transport=transport)
        # The token lives only in memory and is never logged.
        self._token: str | None = None

    async def __aenter__(self) -> "TaskflowClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Send a request and return the decoded JSON body (None when empty)."""
        if self._token is None:
            await self._login()
        response = await self._send(method, path, **kwargs)
        if response.status_code == 401:
            # The token expired or was revoked: log in again and retry exactly once.
            await self._login()
            response = await self._send(method, path, **kwargs)
        _raise_for_status(response)
        return response.json() if response.content else None

    async def _login(self) -> None:
        self._token = None
        try:
            # TaskFlow uses the OAuth2 password form: the email goes in "username".
            response = await self._http.post(
                "/auth/login",
                data={"username": self._settings.email, "password": self._settings.password},
            )
        except httpx.TransportError as error:
            raise _unavailable(error) from None
        if response.status_code == 401:
            raise AuthError("Login failed: check TASKFLOW_EMAIL and TASKFLOW_PASSWORD", 401)
        _raise_for_status(response)
        self._token = response.json()["access_token"]

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            return await self._http.request(method, path, headers=headers, **kwargs)
        except httpx.TransportError as error:
            raise _unavailable(error) from None


def _unavailable(error: httpx.TransportError) -> ApiUnavailableError:
    if isinstance(error, httpx.TimeoutException):
        return ApiUnavailableError("TaskFlow API timed out")
    return ApiUnavailableError("Could not connect to the TaskFlow API; is it running?")


def _raise_for_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    status = response.status_code
    detail = _detail(response)
    if status == 401:
        raise AuthError("Token expired or invalid, and logging in again did not help", status)
    if status == 404:
        raise NotFoundError(f"Not found: {detail}", status)
    if status == 422:
        raise InvalidDataError(f"Invalid data: {detail}", status)
    raise TaskflowError(f"TaskFlow API error {status}: {detail}", status)


def _detail(response: httpx.Response) -> str:
    """Return the API's 'detail' field, or the raw text when it is not JSON."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return response.text or response.reason_phrase
    if isinstance(detail, list):
        # 422 details are a list of {"type", "loc", "msg"} items.
        return "; ".join(
            f"{'.'.join(str(part) for part in item.get('loc', []))}: {item.get('msg', '')}"
            for item in detail
            if isinstance(item, dict)
        )
    return str(detail)
