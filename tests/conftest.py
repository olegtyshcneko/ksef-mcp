import pytest

from ksef_mcp.config import Settings

_SETTINGS_ENV_NAMES = tuple(
    sorted(
        {field_name for field_name in Settings.model_fields}
        | {field_name.upper() for field_name in Settings.model_fields}
    )
)


@pytest.fixture(autouse=True)
def isolate_settings_from_local_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's real .env from affecting unit tests."""
    monkeypatch.setattr(
        Settings,
        "model_config",
        {**Settings.model_config, "env_file": None},
    )
    for env_name in _SETTINGS_ENV_NAMES:
        monkeypatch.delenv(env_name, raising=False)
