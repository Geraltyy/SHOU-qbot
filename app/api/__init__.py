from importlib import import_module


__all__ = ["gateway", "router"]


def __getattr__(name: str):
    if name == "gateway":
        return import_module(f"{__name__}.gateway")
    if name == "router":
        return import_module(f"{__name__}.gateway").router
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
