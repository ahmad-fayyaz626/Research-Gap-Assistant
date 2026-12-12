"""Shared local configuration for the Engine 1 and Engine 2 model clients."""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field

from .contracts import Contract


INCLUDED_ROUTES = frozenset({"chatgpt/gpt-6-luna", "chatgpt/gpt-6.1-sol"})


def reasoning_model() -> str:
    route = os.environ.get("RG_REASONING_MODEL", "").strip()
    if route and route not in INCLUDED_ROUTES:
        raise ValueError("RG_REASONING_MODEL must be chatgpt/gpt-6-luna or chatgpt/gpt-6.1-sol")
    return route


def discovery_models() -> str:
    return reasoning_model() or os.environ.get("RG_OMNIROUTE_MODELS", "").strip()


def engine2_overrides() -> dict:
    load_model_environment()
    values = json.loads(os.environ.get("RG_ENGINE2_SETTINGS", "").strip() or "{}")
    if not isinstance(values, dict):
        raise ValueError("RG_ENGINE2_SETTINGS must be a JSON object")
    if route := reasoning_model():
        values["model"] = route
    return values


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
