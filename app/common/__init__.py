from importlib import import_module


__all__ = ["RESPONSE_ACCOUNTS", "get_response_accounts"]


def __getattr__(name: str):
    module = import_module(f"{__name__}.response_account")
    if name == "RESPONSE_ACCOUNTS":
        return module.RESPONSE_ACCOUNTS
    if name == "get_response_accounts":
        return module.get_response_accounts
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
