import traceback
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from ai.gemini_client import GeminiAssistant
from config import settings
from memory.database import initialize_database, save_chat, get_recent_chats

app = FastAPI(title="JARVIS v0.1", version="0.1.0")
assistant = None
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

@app.on_event("startup")
def startup():
    global assistant
    initialize_database()
    if settings.gemini_api_key and settings.gemini_api_key != "replace_with_your_api_key":
        assistant = GeminiAssistant()

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))

@app.get("/api/health")
def health():
    return {
        "status": "online",
        "app": settings.app_name,
        "ai_configured": assistant is not None,
        "model": settings.gemini_model,
    }

@app.get("/api/tools")
def available_tools():
    return {"tools": [
        {"name": "open_application", "description": "Open Notepad or Calculator."},
        {"name": "get_system_status", "description": "Read CPU, RAM, OS, and uptime."},
    ]}

@app.get("/api/history")
def history():
    return {"items": get_recent_chats(30)}

@app.post("/api/chat")
def chat(request: ChatRequest):
    global assistant
    if assistant is None:
        raise HTTPException(status_code=503, detail="Gemini is not configured. Add your API key to .env and restart JARVIS.")
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    try:
        reply, actions = assistant.reply(message)
        save_chat(message, reply, actions)
        return {"reply": reply, "actions": actions}
    except Exception as exc:
        print("\n========== JARVIS ERROR ==========")
        traceback.print_exc()
        print("==================================\n")

        raise HTTPException(
            status_code=502,
            detail=f"AI request failed: {type(exc).__name__}: {str(exc)}",
        )
