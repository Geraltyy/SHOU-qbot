from importlib import import_module


__all__ = ["MessageReceiver", "MessageProcessorPool", "MessageSender"]


def __getattr__(name: str):
    if name == "MessageReceiver":
        return import_module(f"{__name__}.message_receiver").MessageReceiver
    if name == "MessageProcessorPool":
        return import_module(f"{__name__}.message_processor").MessageProcessorPool
    if name == "MessageSender":
        return import_module(f"{__name__}.message_sender").MessageSender
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
