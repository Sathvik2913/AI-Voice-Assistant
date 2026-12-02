# JARVIS v0.1 — Windows 11

A local-first starter assistant with Gemini function calling and a deliberately small allowlist of Windows tools.

## Capabilities
- Chat with Gemini through a local web interface.
- Open Notepad or Calculator.
- Read CPU, RAM, OS, and uptime information.
- Store conversations and action logs in SQLite.
- Reject tools that are not registered locally.

Microphone, wake-word, Android, smart-home, arbitrary shell commands, and general file access are intentionally out of scope for v0.1.

## Requirements
- Windows 11
- Python 3.11 (64-bit recommended)
- Internet connection
- Gemini API key from https://aistudio.google.com/

Free-tier availability and quotas can change. Do not send confidential work/customer data, passwords, or secrets to a free-tier cloud model.

## Installation
1. Extract this folder to `C:\JARVIS`.
2. Open PowerShell in that folder.
3. Create and activate a virtual environment:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If activation is blocked, run this only in the current PowerShell window, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

4. Install dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

5. Create `.env` and add your API key:

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace `replace_with_your_api_key`. If the configured model is unavailable, set `GEMINI_MODEL` to a model currently available in your Google AI Studio account. Keep `.env` private and never commit it.

6. Start JARVIS:

```powershell
python main.py
```

7. Open http://127.0.0.1:8000.

Stop with Ctrl+C.

## Test prompts
- Hello Jarvis, introduce yourself.
- Open Notepad.
- Please open Calculator.
- What is my computer's system status?
- Show CPU and RAM usage.

## API endpoints
- `GET /` — web chat
- `GET /api/health` — health check
- `GET /api/tools` — registered tools
- `GET /api/history` — recent local history
- `POST /api/chat` — send a message

PowerShell API test:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/chat `
  -Method Post -ContentType "application/json" `
  -Body '{"message":"Open Notepad"}'
```

## Automated tests

```powershell
pytest -q
```

Tests do not call Gemini or launch apps.

## Troubleshooting
- `py -3.11` not found: install Python 3.11 64-bit from https://www.python.org/downloads/ and enable the Python launcher.
- API key error: verify `.env` is in the project root and restart JARVIS.
- Model unavailable: change `GEMINI_MODEL` to a model currently available to your account.
- Quota/rate limit: check AI Studio usage limits; the app reports an error rather than silently changing providers.
- Port in use: set `PORT=8001` in `.env` and browse to `http://127.0.0.1:8001`.

## Safety
- Server binds to `127.0.0.1` only.
- Only Notepad, Calculator, and read-only system status are exposed.
- No generic shell/PowerShell execution is available.
- Keep `.env` private.
