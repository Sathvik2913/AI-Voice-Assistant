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
'''

class GeminiAssistant:
    def __init__(self):
        if not settings.gemini_api_key or settings.gemini_api_key == "replace_with_your_api_key":
            raise RuntimeError("Gemini API key is missing. Add GEMINI_API_KEY to .env.")
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model

    def reply(self, message: str):
        contents = [
            types.Content(role="user", parts=[types.Part.from_text(text=message)])
        ]
        actions = []

        for _ in range(settings.max_tool_rounds):
            response = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
                    temperature=0.2,
                ),
            )

            model_content = response.candidates[0].content if response.candidates else None
            if model_content is not None:
                contents.append(model_content)

            calls = response.function_calls or []
            if not calls:
                return response.text or "I couldn't generate a text response.", actions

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
            contents.append(types.Content(role="user", parts=tool_parts))

        return "I reached the maximum tool steps. Please split the request into smaller tasks.", actions
