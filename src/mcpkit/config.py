"""Server and eval configuration.

Structure lives in YAML; a file may `extends:` another and keys are deep-merged, so a variant
lists only what it changes. Machine-specific values come from MCPKIT_* environment variables.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import yaml
from platformdirs import user_cache_dir
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mcpkit.payments.config import PaymentsConfig
from mcpkit.registry import Spec


class Environment(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MCPKIT_", env_file=".env", extra="ignore")

    cache_dir: str | None = None
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen3:4b"
    llm_api_key: str = "local"
    pay_to: str | None = None
    wallet_key: SecretStr | None = None


class HttpConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cache: bool = True
    cache_dir: str | None = Field(None, description="Defaults to MCPKIT_CACHE_DIR, then the user cache dir.")
    fixtures_dir: str | None = Field(None, description="Serve recorded responses instead of the network.")
    timeout: float = 30.0
    max_attempts: int = Field(4, ge=1, le=10)
    requests_per_second: float = Field(5.0, gt=0)
    user_agent: str = "mcpkit (+https://github.com/MAJIIDMN/mcp-open-data)"

    def resolved_cache_dir(self) -> Path | None:
        if not self.cache or self.fixtures_dir:
            return None
        return Path(self.cache_dir or Environment().cache_dir or user_cache_dir("mcpkit"))


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = "mcpkit"
    instructions: str = ""
    plugins: list[str] = Field(
        default_factory=list,
        description="Modules imported first, so project toolsets can register themselves.",
    )
    toolsets: list[Spec] = Field(default_factory=list)
    http: HttpConfig = HttpConfig()
    output_token_budget: int = Field(6000, ge=200, description="Estimated tokens per tool result.")
    log_level: str = Field("WARNING", description="Server log level; logs go to stderr.")
    payments: PaymentsConfig | None = Field(
        None, description="Charge for listed tools with x402; needs the `payments` extra."
    )

    @field_validator("plugins")
    @classmethod
    def _import_plugins(cls, modules: list[str]) -> list[str]:
        for module in modules:
            try:
                importlib.import_module(module)
            except ImportError as e:
                raise ValueError(f"Cannot import plugin {module!r}: {e}") from e
        return modules


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def read_yaml(path: str | Path, _seen: frozenset[Path] = frozenset()) -> dict[str, Any]:
    path = Path(path).resolve()
    if path in _seen:
        raise ValueError(f"Config extends cycle at {path}")
    data = yaml.safe_load(path.read_text()) or {}
    parent = data.pop("extends", None)
    if parent is None:
        return data
    return deep_merge(read_yaml(path.parent / parent, _seen | {path}), data)


def load_config(path: str | Path) -> ServerConfig:
    path = Path(path)
    config = ServerConfig.model_validate(read_yaml(path))
    fixtures = config.http.fixtures_dir
    if fixtures and not Path(fixtures).is_absolute() and not Path(fixtures).exists():
        # Relative fixture paths in a config file are relative to the repository root it lives under.
        config.http.fixtures_dir = str(path.resolve().parent.parent / fixtures)
    return config
