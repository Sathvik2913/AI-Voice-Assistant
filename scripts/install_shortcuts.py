"""Create (or remove) JARVIS shortcuts on Windows.

    python scripts/install_shortcuts.py              Desktop + Start menu shortcut
    python scripts/install_shortcuts.py --startup    ...and start JARVIS when you sign in
    python scripts/install_shortcuts.py --voice      shortcuts start voice listening too
    python scripts/install_shortcuts.py --remove     remove all JARVIS shortcuts

The shortcuts run JARVIS as a tray app with no console window.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

NAME = "JARVIS.lnk"


def shortcut_spec(voice=False, root=ROOT):
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    return {
        "target": str(pythonw),
        "arguments": f'"{root / "main.py"}" --tray' + (" --voice" if voice else ""),
        "working_dir": str(root),
        "icon": str(root / "desktop" / "jarvis.ico"),
        "description": "JARVIS personal AI assistant",
    }


def folders(shell, startup):
    places = {"Desktop": shell.SpecialFolders("Desktop"), "Start menu": shell.SpecialFolders("Programs")}
    if startup:
        places["Startup"] = shell.SpecialFolders("Startup")
    return places


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--startup", action="store_true", help="also start JARVIS when you sign in")
    parser.add_argument("--voice", action="store_true", help="start voice listening when JARVIS starts")
    parser.add_argument("--remove", action="store_true", help="remove JARVIS shortcuts")
    args = parser.parse_args()

    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")

    if args.remove:
        for place, folder in folders(shell, startup=True).items():
            path = Path(folder) / NAME
            if path.exists():
                path.unlink()
                print(f"Removed {place} shortcut: {path}")
        return

    spec = shortcut_spec(voice=args.voice)
    if not Path(spec["target"]).exists():
        sys.exit(f"Not found: {spec['target']} - create the virtual environment first (see README).")
    from desktop.icon import save_ico
    save_ico(spec["icon"])

    for place, folder in folders(shell, args.startup).items():
        path = Path(folder) / NAME
        link = shell.CreateShortCut(str(path))
        link.TargetPath = spec["target"]
        link.Arguments = spec["arguments"]
        link.WorkingDirectory = spec["working_dir"]
        link.IconLocation = spec["icon"]
        link.Description = spec["description"]
        link.save()
        print(f"{place} shortcut: {path}")
    if not args.startup:
        print("Tip: add --startup to start JARVIS automatically when you sign in.")


if __name__ == "__main__":
    main()
