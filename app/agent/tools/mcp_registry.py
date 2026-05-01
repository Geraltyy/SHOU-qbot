from typing import List, Dict, Any, Optional
from langchain.tools import BaseTool

class MCPRegistry:
    """
    Model Context Protocol (MCP) Registry.
    Standardizes tool registration and format output for LLMs.
    """
    def __init__(self):
        self.tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        self.tools[tool.name] = tool

    def get_tool(self, name: str) -> Optional[BaseTool]:
        return self.tools.get(name)

    def get_all_tools(self) -> List[BaseTool]:
        return list(self.tools.values())

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Return standard tool schema for OpenAI-compatible APIs."""
        try:
            from langchain.tools.render import format_tool_to_openai_tool
            return [format_tool_to_openai_tool(t) for t in self.tools.values()]
        except ImportError:
            # Fallback if specific rendering is missing
            schemas = []
            for t in self.tools.values():
                schemas.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.args_schema.schema() if t.args_schema else {"type": "object", "properties": {}}
                    }
                })
            return schemas

mcp_registry = MCPRegistry()
