import uvicorn
from config import settings
from api.routes import app

if __name__ == "__main__":
    print("JARVIS v0.1 starting...")
    print(f"Open http://{settings.host}:{settings.port} in your browser.")
    uvicorn.run(app, host=settings.host, port=settings.port, reload=False)
