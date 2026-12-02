from google.genai import types
from tools.computer import open_application
from tools.system import get_system_status
from security.permissions import is_tool_allowed

TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="open_application",
        description="Open a supported Windows application. Only Notepad and Calculator are supported.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "application": {
                    "type": "string",
                    "enum": ["notepad", "calculator"],
                    "description": "The supported application name.",
                }
            },
            "required": ["application"],
        },
    ),
    types.FunctionDeclaration(
        name="get_system_status",
        description="Read CPU usage, RAM usage, operating system, processor, and uptime.",
        parameters_json_schema={"type": "object", "properties": {}},
    ),
]

def execute_tool(name: str, arguments: dict) -> dict:
    # Every tool call (web chat and voice) passes through here, so the
    # permission check lives here and runs before anything else.
    if not is_tool_allowed(name):
        return {"ok": False, "message": f"Tool '{name}' is not permitted."}

    if not isinstance(arguments, dict):
        return {"ok": False, "message": "Arguments must be an object."}

    if name == "open_application":
        if set(arguments) != {"application"}:
            return {"ok": False, "message": "Invalid arguments for open_application."}
        app = arguments.get("application")
        if not isinstance(app, str):
            return {"ok": False, "message": "Application must be a string."}
        return open_application(app)

    if name == "get_system_status":
        if arguments:
            return {"ok": False, "message": "get_system_status takes no arguments."}
        return get_system_status()

    return {"ok": False, "message": f"Tool '{name}' is not registered."}
