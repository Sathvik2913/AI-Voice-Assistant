# JARVIS v1.0 — Windows 11

A personal AI assistant for Windows: talk to it ("Hey JARVIS"), type to it in a
dashboard, or use it from your phone. Gemini does the thinking; speech
recognition (Faster-Whisper) and everything else runs on this computer.

The full project guide is [JARVIS.docx](JARVIS.docx).

## What it can do
- **Voice** — say "Hey JARVIS" to wake it, then just talk. It stays awake until you
  say "go to sleep" or nobody speaks for 5 minutes. Say "stop" to interrupt it.
- **Dashboard** — voice controls, live conversation, CPU/memory/disk/battery, a log
  of every action, planner, memory and phone pairing.
- **Desktop automation** — open, switch to and close apps; system, disk, battery,
  network and process info; notes, tasks and spoken reminders; read web pages and
  your documents. Closing apps and deleting things always asks first.
- **Personal memory** — "remember that I prefer Celsius". Secrets (passwords, PINs,
  card numbers) are never stored.
- **Phone** — a chat page for your phone on home Wi-Fi (QR pairing), and Android
  control over ADB (status, notifications, approved apps, media keys).
- **Tray app** — runs in the background with a tray icon; desktop and Start-menu
  shortcuts, optional start with Windows.

## Install
Requires Windows 11, Python 3.11+ (64-bit), a microphone, internet, and a Gemini
API key from https://aistudio.google.com/.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env          # set GEMINI_API_KEY (and GEMINI_MODEL if needed)
```

Keep `.env` private and never commit it.

## Run
**As a desktop app (recommended):** create the shortcuts once, then use them:

```powershell
.\.venv\Scripts\python.exe scripts\install_shortcuts.py             # Desktop + Start menu
.\.venv\Scripts\python.exe scripts\install_shortcuts.py --startup   # also start when you sign in
.\.venv\Scripts\python.exe scripts\install_shortcuts.py --voice     # start voice listening too
.\.venv\Scripts\python.exe scripts\install_shortcuts.py --remove    # remove them
```

The shortcut starts JARVIS with no console window, opens the dashboard and puts
an icon in the tray. The icon's centre shows the voice state (blue = listening,
purple = thinking, green = speaking). Right-click it for: Open dashboard,
Start/Stop voice, Wake, Sleep, Quit. Output goes to `data\jarvis.log`.

**In a terminal:**

```powershell
.\.venv\Scripts\python.exe main.py            # then open http://127.0.0.1:8000
.\.venv\Scripts\python.exe main.py --voice    # also start voice listening
.\.venv\Scripts\python.exe main.py --tray     # tray app with a console
```

Stop with Ctrl+C. Opening JARVIS while it is already running just opens the dashboard.

## Settings (.env)
| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL` | | Gemini access |
| `VOICE_AUTOSTART` | false | start voice listening with the server |
| `AUTO_SLEEP_MINUTES` | 5 | minutes of silence before an awake JARVIS sleeps (0 = only on "sleep") |
| `PHONE_ACCESS` | false | allow a paired phone on home Wi-Fi |
| `ADB_PATH`, `ADB_SERIAL` | | Android phone control |
| `WIKIPEDIA_CONTACT` | | email or URL; Wikipedia lookups need it |
| `PORT` | 8000 | dashboard port |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Tests never call Gemini, open apps, use the microphone or touch the real database.

## Safety
- The server listens only on this computer unless `PHONE_ACCESS=true`; phones must
  pair with a QR code and can only chat and view status.
- Only registered tools run, with checked arguments; there is no shell access.
- Apps, phone apps and phone actions are allowlisted; risky actions need confirmation.
- Web pages on your home network or this computer cannot be read (SSRF protection).
- File tools only see your personal folders.
- Free-tier Gemini: don't send confidential work data, passwords or secrets.

## Troubleshooting
- **JARVIS answers people talking nearby** — while awake, every phrase is a command.
  Say "go to sleep", or lower `AUTO_SLEEP_MINUTES`.
- **"Busy, try again"** — the free Gemini tier allows about 15 requests a minute.
- **Phone can't connect** — allow Python through Windows Firewall for Private networks.
- **Port in use** — set `PORT=8001` in `.env`.
