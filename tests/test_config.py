import pytest

from taskflow_mcp.config import ConfigError, load_settings

VALID = {
    "TASKFLOW_API_URL": "http://127.0.0.1:8000/",
    "TASKFLOW_EMAIL": "tester@example.com",
    "TASKFLOW_PASSWORD": "secret-password",
}


def test_loads_valid_settings_and_trims_trailing_slash():
    settings = load_settings(VALID)
    assert settings.api_url == "http://127.0.0.1:8000"
    assert settings.email == "tester@example.com"
    assert settings.password == "secret-password"


def test_password_is_hidden_from_repr():
    assert "secret-password" not in repr(load_settings(VALID))


def test_reports_every_missing_variable():
    with pytest.raises(ConfigError, match="TASKFLOW_EMAIL, TASKFLOW_PASSWORD"):
        load_settings({"TASKFLOW_API_URL": "http://localhost:8000", "TASKFLOW_EMAIL": "  "})


def test_rejects_url_without_scheme():
    with pytest.raises(ConfigError, match="http:// or https://"):
        load_settings({**VALID, "TASKFLOW_API_URL": "localhost:8000"})
