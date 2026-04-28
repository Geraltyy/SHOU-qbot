from importlib import import_module


__all__ = ["BotAgent", "RAGKnowledgeBase"]


def __getattr__(name: str):
    if name == "BotAgent":
        return import_module(f"{__name__}.bot_agent").BotAgent
    if name == "RAGKnowledgeBase":
        return import_module(f"{__name__}.rag").RAGKnowledgeBase
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
