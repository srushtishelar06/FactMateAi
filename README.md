# FactMate AI

Checks claims, AI answers and PDFs against live web sources, and shows the evidence behind every verdict.

## Easiest way to run it (Windows)

Double-click `START_FACTMATE.bat`. The browser opens by itself. The first time on a new computer, it asks for your Gemini and Tavily keys.

If you received this project as a zip, right-click it and choose **Extract All** first. The zip includes Python, so nothing needs to be installed.

## Run it from source (Python 3.10+)

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # only if you have no .env yet, then add your two keys
.\venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000 and create an account. `samples/solar-system-notes.pdf` is a demo document with two planted errors.

## Database

Nothing to set up. The SQLite file `instance/factmate_app.db` is created on first run. The old `factmate.db` is never changed. To copy its reports into an account:

```powershell
.\venv\Scripts\python.exe -m flask --app app import-legacy you@example.com
```

Forgotten password: `.\venv\Scripts\python.exe -m flask --app app reset-password you@example.com`

## Settings (`.env`)

| Variable | Needed | Purpose |
|---|---|---|
| `GEMINI_API_KEY`, `TAVILY_API_KEY` | Always | The AI and web search services |
| `GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS` | No | Main model, and the ones used when it is busy |
| `GEMINI_RPM`, `DAILY_RUN_LIMIT`, `WORKER_THREADS`, `MAX_PDF_PAGES` | No | Limits (14, 60, 2, 80) |
| `SECRET_KEY`, `FACTMATE_ENV=production`, `DATABASE_URL`, `HOST`, `PORT` | Deployment | See below |

## How a check works

1. Gemini separates the text into factual claims.
2. Tavily runs a neutral and a challenging search for each claim.
3. Gemini marks each source as supporting, contradicting or inconclusive. Quotes that are not on the page are discarded.
4. Python code groups copied articles as one source, finds conflicts and applies the evidence rules. At least two independent sources are needed.
5. Gemini reviews the same evidence separately. TRUE or FALSE is normally given only when both agree.
6. Confidence is a visible checklist (high, moderate, low), not a probability.

## Folders

```
START_FACTMATE.bat   double-click to start
start.py             asks for missing keys, then opens the browser
app.py               the app itself
factmate/engine/     Evidence Intelligence Engine
factmate/services/   Gemini, Tavily, PDF reading, report PDFs, background jobs
factmate/web/        accounts, pages and API
templates/ static/   interface
tests/               automated tests
evaluation/          accuracy benchmark and results
samples/             demo PDF
```

## Tests and accuracy

```powershell
.\venv\Scripts\python.exe -m pip install pytest
.\venv\Scripts\python.exe -m pytest
.\venv\Scripts\python.exe evaluation/run_benchmark.py   # live, uses about 32 searches
```

Benchmark on 3 December 2026: 15 of 16 known claims correct, and no true claim called false or the reverse. This is a small set of well-known facts, so expect lower accuracy on obscure or very recent topics.

## Limitations

- A check usually takes 30 to 90 seconds, and longer when Gemini's free tier is overloaded.
- Free API quotas limit how many checks can run per day.
- Pages behind logins or paywalls cannot be read.
- Scanned PDFs are transcribed, but claims are not highlighted on their pages.
- Verdicts can be wrong. Open the sources before relying on them.

## Deploying publicly

1. Put this folder in its own Git repository (`git init` here). Never commit `.env`.
2. Create a PostgreSQL database. PostgreSQL support is written but has not been tested against a live server.
3. On the host, build with `pip install -r requirements-deploy.txt` and start with `python app.py`.
4. Set both API keys, `FACTMATE_ENV=production`, `SECRET_KEY`, `DATABASE_URL` and `HOST=0.0.0.0`. Use HTTPS.
5. Run one instance only, because checks run inside the app process.
