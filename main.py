import argparse

from config import settings


def main():
    parser = argparse.ArgumentParser(description="JARVIS dashboard and assistant")
    parser.add_argument("--voice", action="store_true",
                        help="start listening for 'Hey JARVIS' immediately")
    parser.add_argument("--tray", action="store_true",
                        help="run as a tray icon (use pythonw for no console window)")
    parser.add_argument("--no-browser", action="store_true",
                        help="with --tray: don't open the dashboard on start")
    args = parser.parse_args()
    if args.voice:
        settings.voice_autostart = True

    # Only listen on the home network when phone access is switched on.
    host = "0.0.0.0" if settings.phone_access else settings.host

    print("JARVIS starting...")
    print(f"Dashboard: http://127.0.0.1:{settings.port}")
    if settings.phone_access:
        from security.phone_access import lan_addresses
        print("Phone access is ON - pair a phone from the dashboard's Phone tab.")
        for ip in lan_addresses():
            print(f"  Phone page: http://{ip}:{settings.port}/phone")
        print("  If the phone can't connect, allow Python through Windows Firewall (Private networks).")

    if args.tray:
        from desktop.tray import run_tray
        run_tray(host, open_browser=not args.no_browser)
    else:
        import uvicorn
        from api.routes import app
        uvicorn.run(app, host=host, port=settings.port, reload=False)


if __name__ == "__main__":
    main()
