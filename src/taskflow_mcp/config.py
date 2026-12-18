"""Settings read from environment variables at startup."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import os


class ConfigError(Exception):
    """Raised when a required environment variable is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    api_url: str
    email: str
    # repr=False keeps the password out of logs and tracebacks.
    password: str = field(repr=False)


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from the environment, failing with a clear message."""
    env = os.environ if environ is None else environ
    names = ("TASKFLOW_API_URL", "TASKFLOW_EMAIL", "TASKFLOW_PASSWORD")
    values = {name: env.get(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(f"Missing environment variables: {', '.join(missing)}")

    api_url = values["TASKFLOW_API_URL"].rstrip("/")
    if not api_url.startswith(("http://", "https://")):
        raise ConfigError("TASKFLOW_API_URL must start with http:// or https://")
    return Settings(
        api_url=api_url,
        email=values["TASKFLOW_EMAIL"],
        # Passwords are used exactly as given, without stripping.
        password=env["TASKFLOW_PASSWORD"],
    )
