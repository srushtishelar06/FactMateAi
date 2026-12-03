"""Run FactMate AI locally:  python app.py"""
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from factmate import create_app  # noqa: E402  (settings must be loaded first)

app = create_app()

if __name__ == "__main__":
    from waitress import serve

    port = int(os.getenv("PORT", "5000"))
    print(f"\n  FactMate AI is running at http://127.0.0.1:{port}\n  Press Ctrl+C to stop.\n")
    serve(app, host=os.getenv("HOST", "127.0.0.1"), port=port, threads=12)
