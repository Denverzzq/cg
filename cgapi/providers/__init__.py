from __future__ import annotations

from cgapi.config import AppConfig
from cgapi.providers.base import RunningProvider
from cgapi.providers.local import LocalProvider
from cgapi.storage import Storage

PROVIDER_REGISTRY: dict[str, type[RunningProvider]] = {
    "local": LocalProvider,
}


def register_provider(name: str, provider_cls: type[RunningProvider]) -> None:
    PROVIDER_REGISTRY[name.strip().lower()] = provider_cls


def create_provider(config: AppConfig, storage: Storage) -> RunningProvider:
    name = config.provider_name.strip().lower()
    provider_cls = PROVIDER_REGISTRY.get(name)
    if provider_cls is None:
        available = ", ".join(sorted(PROVIDER_REGISTRY))
        raise ValueError(f"Unknown provider '{name}'. Available providers: {available}")
    return provider_cls(config, storage)
