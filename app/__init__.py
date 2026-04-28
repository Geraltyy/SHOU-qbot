from importlib import import_module


__all__ = [
    "agent",
    "api",
    "common",
    "message_service",
    "search_service",
    "utils",
    "config",
]


def __getattr__(name: str):
    if name in {"agent", "api", "common", "message_service", "search_service", "utils"}:
        return import_module(f"{__name__}.{name}")
    if name == "config":
        return import_module(f"{__name__}.config").config
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
