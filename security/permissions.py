"""Which tools Gemini may call, and which need the user's explicit "yes" first.

A tool that is not listed here can never run, even if it is registered.
"""

# Read-only, or low-risk actions the user asked for directly.
AUTOMATIC_TOOLS = {
    # Applications
    "open_application", "switch_to_application",
    # System information
    "get_system_status", "get_disk_usage", "get_battery_status", "get_network_status",
    "get_top_processes", "get_current_datetime",
    # Web
    "open_website", "search_web", "read_webpage", "wikipedia_summary",
    # Live internet information (read-only)
    "web_search", "get_weather", "get_news",
    # Notes, tasks, reminders
    "add_note", "list_notes", "search_notes",
    "add_task", "list_tasks", "complete_task",
    "set_reminder", "list_reminders", "cancel_reminder",
    # Documents (read-only, personal folders only)
    "search_files", "open_file", "read_document",
    # Personal memory
    "remember", "recall_memories", "search_past_conversations",
    # Android phone over ADB (read-only status, allowlisted apps, media keys)
    "get_phone_status", "get_phone_notifications", "phone_open_app", "phone_media_control",
}

# Consequential actions: JARVIS must ask, and the user must say yes.
CONFIRMATION_TOOLS = {
    "close_application",      # could lose unsaved work if the user clicks "Don't save"
    "delete_note",            # permanent
    "forget_memory",          # permanent
}


def is_tool_allowed(tool_name: str) -> bool:
    return tool_name in AUTOMATIC_TOOLS or tool_name in CONFIRMATION_TOOLS


def requires_confirmation(tool_name: str) -> bool:
    return tool_name in CONFIRMATION_TOOLS
