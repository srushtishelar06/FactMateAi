"""Starts FactMate AI and opens it in the browser. START_FACTMATE.bat runs this file."""
import os
import re
import runpy
import socket
import threading
import time
import webbrowser
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
KEYS = {"GEMINI_API_KEY": ("Gemini", "https://aistudio.google.com/apikey"),
        "TAVILY_API_KEY": ("Tavily", "https://app.tavily.com")}


def ask_for_keys():
    """Ask for API keys that are not set yet. Keys already in .env are left alone."""
    saved = dotenv_values(ENV) if ENV.exists() else {}
    missing = [name for name in KEYS if (saved.get(name) or "put_your").startswith("put_your") and not os.getenv(name)]
    if not missing:
        return
    print("\n  FIRST TIME SETUP\n  FactMate AI needs two free API keys. Paste each one (right-click pastes) and press Enter.")
    text = (ENV if ENV.exists() else ROOT / ".env.example").read_text(encoding="utf-8")
    for name in missing:
        label, link = KEYS[name]
        value = ""
        while not value:
            value = input(f"\n  {label} key (get one at {link}): ").strip().strip("\"'")
        line = f"{name}={value}"
        text, found = re.subn(rf"^{name}=.*$", lambda _: line, text, flags=re.M)
        if not found:
            text = f"{line}\n{text}"
    ENV.write_text(text, encoding="utf-8")
    os.system("cls" if os.name == "nt" else "clear")    # do not leave the keys on screen
    print("\n  Keys saved on this computer.")


def free_port():
    for port in range(5000, 5020):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("  No free port was found. Restart the computer and try again.")


def open_when_ready(port):
    for _ in range(120):
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                webbrowser.open(f"http://localhost:{port}")
                return
        time.sleep(0.5)


if __name__ == "__main__":
    ask_for_keys()
    port = free_port()
    os.environ["PORT"] = str(port)
    print("\n  Starting FactMate AI. Keep this window open while you use it.")
    threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
