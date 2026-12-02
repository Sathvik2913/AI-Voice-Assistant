AUTOMATIC_TOOLS = {"open_application", "get_system_status"}

def is_tool_allowed(tool_name: str) -> bool:
    return tool_name in AUTOMATIC_TOOLS
