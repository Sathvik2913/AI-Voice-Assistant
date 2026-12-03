"""Every tool Gemini can use, and the single gate all tool calls pass through.

execute_tool() checks, in order: permission -> argument validation ->
confirmation (for consequential tools) -> run. Any exception inside a tool is
turned into an error result, so a failing tool never crashes JARVIS.
"""

from google.genai import types

from security.permissions import is_tool_allowed, requires_confirmation
from tools import android, computer, files, internet, memory_tools, productivity, system, web
from tools.base import Tool, b, i, normalize, s, validate

APP = s("The application.", enum=computer.APP_NAMES)
ID = lambda what: i(f"The {what} number (from the list).", minimum=1)

TOOLS = [
    # --- Applications ---
    Tool("open_application", "Open an allowed Windows application and bring it to the front.",
         computer.open_application, {"application": APP}, ("application",)),
    Tool("switch_to_application", "Bring an already open allowed application to the front.",
         computer.switch_to_application, {"application": APP}, ("application",)),
    Tool("close_application", "Close all windows of an allowed application, like clicking X "
         "(the app may ask to save). Needs the user's confirmation.",
         computer.close_application, {"application": APP}, ("application",)),

    # --- System ---
    Tool("get_system_status", "Read CPU usage, RAM usage, operating system, processor, and uptime.",
         system.get_system_status),
    Tool("get_disk_usage", "Free and used space on each drive.", system.get_disk_usage),
    Tool("get_battery_status", "Battery percentage, whether it is charging, and time remaining.",
         system.get_battery_status),
    Tool("get_network_status", "Internet connectivity, Wi-Fi network name, connected adapters and data used.",
         system.get_network_status),
    Tool("get_top_processes", "The programs using the most memory or CPU right now.",
         system.get_top_processes,
         {"sort_by": s("Sort by memory or cpu.", enum=["memory", "cpu"]),
          "limit": i("How many programs (1-10).", minimum=1, maximum=10)}),
    Tool("get_current_datetime", "The current local date, time and time zone.", system.get_current_datetime),

    # --- Web ---
    Tool("open_website", "Open a website in the user's browser.", web.open_website,
         {"url": s("The website address, e.g. https://www.bbc.com or youtube.com.", maxLength=500)}, ("url",)),
    Tool("web_search", "Search the internet and get the top results (title, link, snippet) to answer "
         "questions about current events, facts you're unsure of, prices, scores, releases and anything "
         "recent. Follow up with read_webpage on a result when the snippets aren't enough.",
         internet.web_search,
         {"query": s("What to search for.", minLength=1, maxLength=300),
          "max_results": i("How many results (1-8).", minimum=1, maximum=8)}, ("query",)),
    Tool("get_weather", "Current weather and forecast for a place. Leave place empty for the user's home.",
         internet.get_weather,
         {"place": s("City or town, e.g. 'Hyderabad' or 'London, UK'.", maxLength=100),
          "days": i("Forecast days including today (1-7).", minimum=1, maximum=7)}),
    Tool("get_news", "Latest news headlines from the user's country edition (India by default). topic: "
         "leave empty for today's top stories (also for 'news in India' / 'today's news'), a section "
         "(world, nation, business, technology, entertainment, sports, science, health) or search words.",
         internet.get_news,
         {"topic": s("Section or search words.", maxLength=100),
          "limit": i("How many headlines (1-15).", minimum=1, maximum=15)}),
    Tool("search_web", "Open a web search in the user's browser (only when they want to see it themselves).",
         web.search_web,
         {"query": s("What to search for.", minLength=1, maxLength=300)}, ("query",)),
    Tool("read_webpage", "Download a public web page and return its text, to summarise or answer from.",
         web.read_webpage, {"url": s("The page address.", maxLength=500)}, ("url",)),
    Tool("wikipedia_summary", "Look up a topic on Wikipedia and return the article summary.",
         web.wikipedia_summary, {"topic": s("The topic.", minLength=1, maxLength=200)}, ("topic",)),

    # --- Notes ---
    Tool("add_note", "Save a note for the user.", productivity.add_note,
         {"text": s("The note.", minLength=1, maxLength=2000)}, ("text",)),
    Tool("list_notes", "List the most recent notes.", productivity.list_notes,
         {"limit": i("How many (1-30).", minimum=1, maximum=30)}),
    Tool("search_notes", "Find notes containing some words.", productivity.search_notes,
         {"query": s("Words to look for.", minLength=1, maxLength=200)}, ("query",)),
    Tool("delete_note", "Permanently delete a note. Needs the user's confirmation.",
         productivity.delete_note, {"note_id": ID("note")}, ("note_id",)),

    # --- Tasks ---
    Tool("add_task", "Add a task to the user's to-do list.", productivity.add_task,
         {"title": s("The task.", minLength=1, maxLength=300),
          "due_date": s("Optional due date as YYYY-MM-DD.", maxLength=10)}, ("title",)),
    Tool("list_tasks", "List the user's tasks.", productivity.list_tasks,
         {"include_completed": b("Also show finished tasks.")}),
    Tool("complete_task", "Mark a task as done.", productivity.complete_task,
         {"task_id": ID("task")}, ("task_id",)),

    # --- Reminders ---
    Tool("set_reminder", "Remind the user of something later. Give minutes_from_now OR at_time.",
         productivity.set_reminder,
         {"message": s("What to remind the user about.", minLength=1, maxLength=300),
          "minutes_from_now": i("Minutes from now (1-10080).", minimum=1, maximum=10080),
          "at_time": s("Local time as HH:MM (next occurrence) or YYYY-MM-DD HH:MM.", maxLength=16)},
         ("message",)),
    Tool("list_reminders", "List upcoming reminders.", productivity.list_reminders),
    Tool("cancel_reminder", "Cancel an upcoming reminder.", productivity.cancel_reminder,
         {"reminder_id": ID("reminder")}, ("reminder_id",)),

    # --- Personal memory ---
    Tool("remember", "Save a lasting fact or preference about the user (only when they ask you to "
         "remember something, or clearly want it kept). Never for passwords or other secrets.",
         memory_tools.remember,
         {"text": s("The fact, written as a full sentence about the user.", minLength=3, maxLength=500),
          "category": s("Kind of memory.", enum=memory_tools.CATEGORIES)}, ("text",)),
    Tool("recall_memories", "List or search what you have been asked to remember.",
         memory_tools.recall_memories, {"query": s("Optional words to look for.", maxLength=200)}),
    Tool("forget_memory", "Permanently forget a saved memory. Needs the user's confirmation.",
         memory_tools.forget_memory, {"memory_id": ID("memory")}, ("memory_id",)),
    Tool("search_past_conversations", "Search earlier conversations with the user (older than the "
         "current conversation) for some words.", memory_tools.search_past_conversations,
         {"query": s("Words to look for.", minLength=2, maxLength=200)}, ("query",)),

    # --- Android phone (ADB) ---
    Tool("get_phone_status", "The connected Android phone's model, Android version, battery and storage.",
         android.get_phone_status),
    Tool("get_phone_notifications", "Recent notifications on the connected Android phone.",
         android.get_phone_notifications, {"limit": i("How many (1-15).", minimum=1, maximum=15)}),
    Tool("phone_open_app", "Open an allowed app on the connected Android phone.", android.phone_open_app,
         {"app": s("The app.", enum=sorted(android.PHONE_APPS))}, ("app",)),
    Tool("phone_media_control", "Media and volume keys on the connected Android phone.",
         android.phone_media_control, {"action": s("The key.", enum=sorted(android.MEDIA_KEYS))}, ("action",)),

    # --- Documents ---
    Tool("search_files", "Search the user's Desktop, Documents, Downloads, Pictures, Music and Videos "
         "folders for files whose name contains the given words.", files.search_files,
         {"query": s("Words in the file name.", minLength=1, maxLength=200)}, ("query",)),
    Tool("open_file", "Open a document, image or media file (use a path from search_files).",
         files.open_file, {"path": s("Full path of the file.", maxLength=1000)}, ("path",)),
    Tool("read_document", "Read the text of a .txt, .md, .csv, .log, .json or .docx file "
         "(use a path from search_files).", files.read_document,
         {"path": s("Full path of the file.", maxLength=1000)}, ("path",)),
]

# Consequential tools get a `confirmed` flag that Gemini may only set after the user said yes.
for _tool in TOOLS:
    if requires_confirmation(_tool.name):
        _tool.properties["confirmed"] = b("Set to true ONLY after the user explicitly said yes to this action.")

TOOLS_BY_NAME = {t.name: t for t in TOOLS}

TOOL_DECLARATIONS = [
    types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.schema)
    for t in TOOLS
]


def execute_tool(name: str, arguments: dict) -> dict:
    # Every tool call (web chat and voice) passes through here, so the
    # permission check lives here and runs before anything else.
    if not is_tool_allowed(name):
        return {"ok": False, "message": f"Tool '{name}' is not permitted."}
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return {"ok": False, "message": f"Tool '{name}' is not registered."}

    error = validate(tool, arguments)
    if error:
        return {"ok": False, "message": error}
    arguments = normalize(tool, arguments)

    if requires_confirmation(name):
        if arguments.pop("confirmed", False) is not True:
            return {"ok": False, "needs_confirmation": True,
                    "message": "Not done. Ask the user to confirm this action, and only call the tool "
                               "again with confirmed=true after they clearly say yes."}

    try:
        result = tool.handler(**arguments)
    except Exception as exc:
        return {"ok": False, "message": f"{name} failed ({type(exc).__name__}: {exc})."}
    return result if isinstance(result, dict) else {"ok": True, "result": result}
