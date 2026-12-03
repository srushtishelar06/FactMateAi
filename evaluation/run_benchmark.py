"""Measure the Evidence Engine on claims whose answers are already known.

    python evaluation/run_benchmark.py

Uses the live Gemini and Tavily services (about 40 searches) and writes results.json.
"""
import json
import logging
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(HERE.parent / ".env")

from factmate.config import Config  # noqa: E402
from factmate.engine.pipeline import EvidenceEngine  # noqa: E402
from factmate.services.gemini import GeminiClient  # noqa: E402
from factmate.services.tavily import TavilyClient  # noqa: E402

BATCH = 6


def main():
    logging.basicConfig(level=logging.ERROR)
    config = Config()
    llm = GeminiClient(config.GEMINI_API_KEY, config.GEMINI_MODELS, config.GEMINI_RPM)
    search = TavilyClient(config.TAVILY_API_KEY)
    cases = json.loads((HERE / "claims.json").read_text(encoding="utf-8"))
    rows, started = [], time.monotonic()

    for i in range(0, len(cases), BATCH):
        batch = cases[i:i + BATCH]
        text = " ".join(claim for _, claim in batch)
        result = EvidenceEngine(llm, search, "standard").run(text, rewrite=False)
        for expected, claim in batch:
            start = text.index(claim)
            # The engine may split or shorten a sentence, so match by position in the text.
            found = [c for c in result.claims if c.span and start <= c.span[0] < start + len(claim)]
            verdicts = [c.verdict for c in found]
            got = verdicts[0] if len(set(verdicts)) == 1 else "PARTIALLY TRUE" if verdicts else "NOT CHECKED"
            rows.append({"claim": claim, "expected": expected, "verdict": got, "correct": got == expected,
                         "confidence": found[0].confidence if found else None, "explanation": found[0].explanation if found else ""})
            print(f"{'ok  ' if got == expected else 'MISS'} {expected:15} -> {got:15} {claim}", flush=True)

    right = sum(r["correct"] for r in rows)
    wrong_way = sum({r["expected"], r["verdict"]} == {"TRUE", "FALSE"} for r in rows)
    summary = {"date": time.strftime("%Y-%m-%d"), "model": llm.last_model, "claims": len(rows), "correct": right, "true_false_reversed": wrong_way,
               "seconds": round(time.monotonic() - started), "searches": search.calls}
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "results": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{right} of {len(rows)} correct. {wrong_way} verdicts reversed (true called false or the other way round).")
    print("Verdicts given:", dict(Counter(r["verdict"] for r in rows)))


if __name__ == "__main__":
    main()
