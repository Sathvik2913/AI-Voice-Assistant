import asyncio
import json
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from ai.gemini_client import GeminiAssistant, friendly_error
from config import settings
from core.events import bus
from core.reminders import ReminderScheduler
from memory.database import initialize_database, save_chat, get_recent_chats
from security import phone_access
from tools import android, memory_tools
from tools.productivity import planner_snapshot
from tools.registry import TOOL_DECLARATIONS
from tools.system import get_live_stats

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class Services:
    assistant = None      # GeminiAssistant shared by text chat and voice (one memory)
    voice = None          # VoiceService
    reminders = None      # ReminderScheduler


services = Services()


def _ai_configured():
    return bool(settings.gemini_api_key) and settings.gemini_api_key != "replace_with_your_api_key"


@asynccontextmanager
async def lifespan(app):
    initialize_database()
    if _ai_configured():
        from voice.service import VoiceService
        services.assistant = GeminiAssistant()
        services.assistant.restore_recent()
        services.voice = VoiceService(bus, services.assistant)
        if settings.voice_autostart:
            services.voice.start()
    services.reminders = ReminderScheduler(
        bus, announce=lambda text: services.voice is not None and services.voice.announce(text))
    services.reminders.start()
    yield
    services.reminders.stop()
    if services.voice is not None:
        services.voice.stop()


app = FastAPI(title="JARVIS", version="1.0.0", lifespan=lifespan)


def _hostname(host_header):
    """'127.0.0.1:8000' -> '127.0.0.1', '[::1]:8000' -> '[::1]'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.split(":")[0]


def _deny(status, detail, request: Request = None):
    if request is not None and request.url.path == "/phone":       # a person in a browser
        return HTMLResponse(
            "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<body style='font:17px system-ui;background:#07111f;color:#eaf3ff;padding:32px'>"
            f"<h2>JARVIS</h2><p>{detail}</p></body>", status_code=status)
    return JSONResponse({"detail": detail}, status_code=status)


def _is_phone(request: Request):
    return not phone_access.is_loopback(request.client.host if request.client else "")


@app.middleware("http")
async def security_guard(request: Request, call_next):
    host = _hostname(request.headers.get("host", ""))
    phone = _is_phone(request)

    if not phone:
        # This computer: only requests addressed to localhost (blocks DNS-rebinding tricks).
        if host not in LOCAL_HOSTS:
            return _deny(403, "Host not allowed.")
    else:
        # Another device on the network: only when phone access is on, only to
        # this computer's LAN address, only when paired, only allowed routes.
        if not settings.phone_access:
            return _deny(403, "Phone access is turned off (PHONE_ACCESS=false).")
        if host not in phone_access.lan_addresses():
            return _deny(403, "Host not allowed.")
        if request.method == "GET" and request.url.path == "/phone" and "key" in request.query_params:
            if not phone_access.key_matches(request.query_params["key"]):
                return _deny(403, "This pairing link is no longer valid. Scan the QR code on the dashboard again.", request)
            # Store the key in a cookie and drop it from the address bar.
            response = RedirectResponse("/phone", status_code=303)
            response.set_cookie(phone_access.COOKIE_NAME, request.query_params["key"],
                                max_age=phone_access.COOKIE_MAX_AGE, httponly=True, samesite="strict")
            return response
        if not phone_access.key_matches(request.cookies.get(phone_access.COOKIE_NAME)):
            return _deny(401, "Not paired. Scan the QR code in the JARVIS dashboard (Phone tab).", request)
        if (request.method, request.url.path) not in phone_access.PHONE_ROUTES:
            return _deny(403, "Phones can only chat and view status.")

    # Changes must come from JARVIS's own pages: a custom header cannot be sent
    # cross-site without a CORS preflight, which this server never approves.
    if request.method not in SAFE_METHODS and request.headers.get("x-jarvis") != "1":
        return _deny(403, "Missing X-JARVIS header.")
    return await call_next(request)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def _require_ai():
    if services.assistant is None:
        raise HTTPException(status_code=503, detail="Gemini is not configured. Add your API key to .env and restart JARVIS.")


def _require_voice():
    _require_ai()
    return services.voice


# --- Pages -------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def home():
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/phone", response_class=HTMLResponse)
def phone_page():
    return HTMLResponse((WEB_DIR / "phone.html").read_text(encoding="utf-8"))


_FAVICON = None


@app.get("/favicon.ico")
def favicon():
    global _FAVICON
    if _FAVICON is None:
        import io
        from desktop.icon import make_icon
        buf = io.BytesIO()
        make_icon("listening", 64).save(buf, format="PNG")
        _FAVICON = buf.getvalue()
    return Response(_FAVICON, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/phone/manifest.json")
def phone_manifest():
    return JSONResponse({"name": "JARVIS", "short_name": "JARVIS", "start_url": "/phone",
                         "display": "standalone", "background_color": "#07111f", "theme_color": "#07111f"})


# --- Phone pairing and ADB (dashboard only: not in PHONE_ROUTES) ---------------------

@app.get("/api/phone/pairing")
def phone_pairing():
    if not settings.phone_access:
        return {"enabled": False, "urls": [], "qr_svg": None}
    import segno
    urls = phone_access.pairing_urls()
    qr = segno.make(urls[0], error="m").svg_data_uri(scale=5, dark="#eaf3ff", light="#0d1b2c") if urls else None
    return {"enabled": True, "urls": urls, "qr_svg": qr}


@app.post("/api/phone/new-key")
def phone_new_key():
    phone_access.rotate_key()
    bus.publish("phone_unpaired")
    return phone_pairing()


@app.get("/api/phone/adb")
def phone_adb_status():
    return android.connection_status()


# --- Status ------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {
        "status": "online",
        "app": settings.app_name,
        "ai_configured": services.assistant is not None,
        "model": settings.gemini_model,
    }


@app.get("/api/state")
def state():
    voice = services.voice.status() if services.voice else {"state": "off", "awake": False, "running": False}
    return {"voice": voice, "ai_configured": services.assistant is not None,
            "model": settings.gemini_model}


@app.get("/api/system")
def system_stats():
    return get_live_stats()


@app.get("/api/tools")
def available_tools():
    return {"tools": [{"name": d.name, "description": d.description} for d in TOOL_DECLARATIONS]}


@app.get("/api/planner")
def planner():
    return planner_snapshot()


class MemoryRequest(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    category: str = Field(default="other", pattern="^(preference|personal|fact|other)$")


@app.get("/api/memories")
def memories():
    return memory_tools.recall_memories()


@app.post("/api/memories")
def add_memory(request: MemoryRequest):
    result = memory_tools.remember(request.text, request.category)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@app.delete("/api/memories/{memory_id}")
def delete_memory(memory_id: int):
    # The dashboard asks "are you sure?" before calling this.
    result = memory_tools.forget_memory(memory_id)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["message"])
    return result


@app.get("/api/history")
def history():
    return {"items": get_recent_chats(30)}


# --- Chat --------------------------------------------------------------------

@app.post("/api/chat")
def chat(request: ChatRequest, http_request: Request):
    _require_ai()
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    source = "phone" if _is_phone(http_request) else "text"
    bus.publish("message", role="user", text=message, source=source)
    try:
        reply, actions = services.assistant.reply(message, spoken=False)
    except Exception as exc:
        print("\n========== JARVIS ERROR ==========")
        traceback.print_exc()
        print("==================================\n")
        explanation = friendly_error(exc)
        bus.publish("error", source=source, message=explanation)
        raise HTTPException(status_code=502, detail=explanation)
    save_chat(message, reply, actions)
    bus.publish("message", role="jarvis", text=reply, source=source, actions=actions)
    return {"reply": reply, "actions": actions}


# --- Voice controls ------------------------------------------------------------

VOICE_ACTIONS = {
    "start": lambda v: v.start(),
    "stop": lambda v: v.stop(),
    "wake": lambda v: v.wake(),
    "sleep": lambda v: v.sleep(),
    "stop-speaking": lambda v: v.stop_speaking(),
}


@app.post("/api/voice/{action}")
def voice_control(action: str):
    if action not in VOICE_ACTIONS:
        raise HTTPException(status_code=404, detail="Unknown voice action.")
    voice = _require_voice()
    if action not in ("start", "stop") and not voice.running:
        raise HTTPException(status_code=409, detail="Voice is not running. Start it first.")
    VOICE_ACTIONS[action](voice)
    return voice.status()


# --- Live events (Server-Sent Events) ---------------------------------------------

@app.get("/api/events")
async def events(request: Request, after: int = 0):
    handle = bus.subscribe()               # subscribe first, then replay: no gaps

    async def stream():
        try:
            for event in bus.recent(after):
                yield f"id: {event['id']}\ndata: {json.dumps(event, default=str)}\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(handle[1].get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield f"id: {event['id']}\ndata: {json.dumps(event, default=str)}\n\n"
        finally:
            bus.unsubscribe(handle)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
