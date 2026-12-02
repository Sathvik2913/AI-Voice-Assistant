import argparse

import uvicorn

from config import settings
from api.routes import app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JARVIS dashboard and assistant")
    parser.add_argument("--voice", action="store_true",
                        help="start listening for 'Hey JARVIS' immediately")
    args = parser.parse_args()
    if args.voice:
        settings.voice_autostart = True

    print("JARVIS starting...")
    print(f"Dashboard: http://{settings.host}:{settings.port}")
    uvicorn.run(app, host=settings.host, port=settings.port, reload=False)
