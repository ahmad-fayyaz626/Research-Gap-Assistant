"""Shared local configuration for the Engine 1 and Engine 2 model clients."""

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field

from .contracts import Contract


def load_model_environment() -> None:
    load_dotenv(dotenv_path=Path.cwd() / ".env", override=False, interpolate=False)


def omniroute_credentials() -> tuple[str, str]:
    return (os.environ.get("OMNIROUTE_API_KEY", "").strip(),
            os.environ.get("RG_OMNIROUTE_BASE_URL", "").strip())


class Engine1ModelSettings(Contract):
    prompt: str | None = None
    output_tokens: int = Field(default=384, ge=1, le=384)
    timeout: float | None = Field(default=None, gt=0, allow_inf_nan=False)


def engine1_model_settings() -> Engine1ModelSettings:
    raw = os.environ.get("RG_ENGINE1_OMNIROUTE_SETTINGS", "").strip()
    return Engine1ModelSettings.model_validate_json(raw) if raw else Engine1ModelSettings()
