from importlib import import_module


__all__ = [
    "RedisCache",
    "DatabasePool",
    "KafkaProducer",
    "KafkaConsumer",
    "KafkaEnvelope",
    "logger",
]


def __getattr__(name: str):
    if name == "RedisCache":
        return import_module(f"{__name__}.cache").RedisCache
    if name == "DatabasePool":
        return import_module(f"{__name__}.database").DatabasePool
    if name == "logger":
        return import_module(f"{__name__}.logger").logger
    if name in {"KafkaProducer", "KafkaConsumer", "KafkaEnvelope"}:
        module = import_module(f"{__name__}.kafka")
        return getattr(module, name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
