"""Name -> factory registries. Configs pick implementations by name; callers never branch on it."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class Spec(BaseModel):
    """`{impl: <name>, ...params}` from YAML. Params are validated by the implementation's model."""

    model_config = ConfigDict(extra="allow")
    impl: str

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Registry(Generic[T]):
    def __init__(self, kind: str, builtins: str | None = None):
        self.kind = kind
        self._builtins = builtins
        self._entries: dict[str, tuple[Callable[..., T], type[BaseModel]]] = {}

    def register(self, name: str, params: type[BaseModel] | None = None):
        if name in self._entries:
            raise ValueError(f"{self.kind} '{name}' is already registered")

        def deco(factory: Callable[..., T]) -> Callable[..., T]:
            self._entries[name] = (factory, params or NoParams)
            return factory

        return deco

    def names(self) -> list[str]:
        self._load_builtins()
        return sorted(self._entries)

    def create(self, spec: Spec | dict[str, Any] | str, **deps: Any) -> T:
        if isinstance(spec, str):
            spec = Spec(impl=spec)
        elif not isinstance(spec, Spec):
            spec = Spec.model_validate(spec)
        factory, params_model = self._lookup(spec.impl)
        unknown = set(spec.params) - set(params_model.model_fields)
        if unknown:
            raise ValueError(f"{self.kind} '{spec.impl}' got unknown params: {sorted(unknown)}")
        return factory(params_model.model_validate(spec.params), **deps)

    def _load_builtins(self) -> None:
        # Deferred: builtin modules import this one to register themselves.
        if self._builtins:
            importlib.import_module(self._builtins)

    def _lookup(self, name: str) -> tuple[Callable[..., T], type[BaseModel]]:
        if name not in self._entries:
            self._load_builtins()
        if name not in self._entries:
            available = ", ".join(self.names()) or "none"
            raise KeyError(f"Unknown {self.kind} '{name}'. Available: {available}")
        return self._entries[name]


TOOLSETS: Registry = Registry("toolset")
AGENTS: Registry = Registry("agent", builtins="mcpkit.agents")
CHECKERS: Registry = Registry("checker", builtins="mcpkit.evals.checkers")
