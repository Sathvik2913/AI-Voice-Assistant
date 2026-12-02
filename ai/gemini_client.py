import threading

from google import genai
from google.genai import types
from config import settings
from tools.registry import TOOL_DECLARATIONS, execute_tool

SYSTEM_INSTRUCTION = '''
You are JARVIS, a helpful personal desktop assistant on Windows 11.
Be concise and honest. You can only perform actions through the tools provided.
Never claim an action succeeded unless its tool result confirms it.
Never request passwords, API keys, or secrets.
Do not attempt arbitrary shell commands, PowerShell, deletion, administrator access,
or actions outside the provided tools. If a request is unsupported, explain why.
You can see the recent conversation. Use it to understand follow-up requests such as
"open it again" or "and the CPU?", but always call a tool again for fresh actions or readings.
'''

# Short-term memory: how many recent exchanges (user message + JARVIS's answer,
# including any tool calls) are sent to Gemini with each new message.
MAX_HISTORY_TURNS = 10


class GeminiAssistant:
    def __init__(self):
        if not settings.gemini_api_key or settings.gemini_api_key == "replace_with_your_api_key":
            raise RuntimeError("Gemini API key is missing. Add GEMINI_API_KEY to .env.")
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model
        self._history = []              # list of turns; each turn is a list of Content
        self._lock = threading.Lock()   # web requests may arrive concurrently

    def reset(self):
        """Forget the conversation (start a new one)."""
        with self._lock:
            self._history.clear()

    def reply(self, message: str):
        with self._lock:
            return self._reply(message)

    def _remember(self, turn):
        self._history.append(turn)
        del self._history[:-MAX_HISTORY_TURNS]

    def _reply(self, message: str):
        turn = [
            types.Content(role="user", parts=[types.Part.from_text(text=message)])
        ]
        actions = []

        for _ in range(settings.max_tool_rounds):
            history = [content for past in self._history for content in past]
            response = self.client.models.generate_content(
                model=self.model,
                contents=history + turn,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
                    temperature=0.2,
                ),
            )

            model_content = response.candidates[0].content if response.candidates else None
            if model_content is not None:
                turn.append(model_content)

            calls = response.function_calls or []
            if not calls:
                text = response.text or "I couldn't generate a text response."
                if model_content is None:
                    turn.append(types.Content(role="model", parts=[types.Part.from_text(text=text)]))
                self._remember(turn)
                return text, actions

            tool_parts = []
            for call in calls:
                name = call.name or ""
                args = dict(call.args or {})
                result = execute_tool(name, args)
                actions.append({"tool": name, "arguments": args, "result": result})
                tool_parts.append(
                    types.Part.from_function_response(
                        name=name,
                        response={"result": result},
                    )
                )
            turn.append(types.Content(role="user", parts=tool_parts))

        # Unfinished turns are not remembered, so history always ends on a model answer.
        return "I reached the maximum tool steps. Please split the request into smaller tasks.", actions
