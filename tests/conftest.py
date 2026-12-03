"""Test setup. The two external services are replaced with stubs so tests are fast,
repeatable and free. The application itself always uses the live services."""
import re
import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factmate import create_app  # noqa: E402
from factmate.errors import ServiceError  # noqa: E402
from factmate.web import auth  # noqa: E402

TEXT = "Canberra is the capital of Australia. The Eiffel Tower was completed in 1899."
PASSWORD = "correct-horse-battery"


class StubSearch:
    """Three independent sites per topic, one of them disagreeing about the tower."""
    configured = True

    def __init__(self):
        self.calls, self.error = 0, None

    def fork(self):
        return self

    def search(self, query, max_results=8):
        if self.error:
            raise self.error
        self.calls += 1
        topic = "canberra" if re.search("canberra|australia", query, re.I) else "tower"
        body = {"canberra": ["Canberra is the capital city of Australia.", "Australia's capital is Canberra, not Sydney.", "The capital, Canberra, was founded in 1913."],
                "tower": ["The Eiffel Tower was completed in 1889.", "Work on the tower finished in March 1889.", "The tower opened to the public in 1889."]}[topic]
        return [{"title": f"{topic} page {i}", "url": f"https://site{i}-{topic}.example/{topic}", "content": text,
                 "raw": f"Published 12 March 2024. {text} Page {i} of this {topic} site has more unrelated detail.", "score": 0.9 - i / 10, "published": None}
                for i, text in enumerate(body)]


class StubLLM:
    """Answers each prompt with the schema it asked for."""
    configured, last_model = True, "stub-model"

    def __init__(self):
        self.calls, self.error = 0, None

    def fork(self):
        return self

    def generate(self, prompt, schema, system=None, images=None, temperature=0.1):
        if self.error:
            raise self.error
        self.calls += 1
        keys = set(schema["properties"])
        if keys == {"claims", "internal_conflicts"}:
            claims = []
            for quote in ("Canberra is the capital of Australia", "The Eiffel Tower was completed in 1899"):
                if quote in " ".join(prompt.split()):
                    claims.append({"text": quote + ".", "quote": quote, "type": "date" if "1899" in quote else "place", "time_sensitive": False,
                                   "entities": [{"name": "Australia", "type": "place"}], "question": quote, "challenge": quote + " wrong"})
            return {"claims": claims, "internal_conflicts": []}
        if keys == {"evidence"}:
            wrong = "1899" in prompt
            return {"evidence": [{"source": int(n), "stance": "contradicts" if wrong else "supports", "directness": "direct",
                                  "quote": body.split(".")[0], "stated_value": "1889" if wrong else "Canberra", "context": "", "reason": "It says so."}
                                 for n, body in re.findall(r'<passage source="(\d+)"[^>]*>\n(.*?)\n</passage>', prompt, re.S)]}
        if keys == {"claims"}:
            return {"claims": [{"claim": int(n), "verdict": "FALSE" if "1899" in text else "TRUE", "explanation": "The sources agree [S1] [S99].",
                                "correction": "The Eiffel Tower was completed in 1889." if "1899" in text else "", "uncertainty": "", "conflicts": []}
                               for n, text in re.findall(r"CLAIM (\d+): (.*)", prompt)]}
        if keys == {"answer", "caveat", "followups"}:
            return {"answer": "Canberra is the capital of Australia [1][9].", "caveat": "", "followups": ["When was it founded?"]}
        if keys == {"query"}:
            return {"query": "Canberra population"}
        if keys == {"text"}:
            return {"text": TEXT.replace("1899", "1889")}
        raise AssertionError(f"Unexpected schema {keys}")


@pytest.fixture
def llm():
    return StubLLM()


@pytest.fixture
def search():
    return StubSearch()


@pytest.fixture
def app(tmp_path, llm, search):
    auth._failures.clear()
    return create_app({"TESTING": True, "JOBS_INLINE": True, "WTF_CSRF_ENABLED": False, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}"}, llm, search)


@pytest.fixture
def anon(app):
    return app.test_client()


def register(app, email="asha@example.com", name="Asha Rao"):
    client = app.test_client()
    response = client.post("/signup", data={"name": name, "email": email, "password": PASSWORD})
    assert response.status_code == 302, response.text
    return client


@pytest.fixture
def user(app):
    return register(app)


@pytest.fixture
def other(app):
    return register(app, "ben@example.com", "Ben Other")


@pytest.fixture
def report(user):
    response = user.post("/api/verify", json={"text": TEXT, "origin": "ChatGPT"})
    assert response.status_code == 202, response.text
    return response.json["id"]


def make_pdf(text=TEXT, pages=1, **options):
    doc = fitz.open()
    for _ in range(pages):
        page = doc.new_page()
        if text:
            page.insert_textbox(fitz.Rect(72, 72, 300, 400), text, fontsize=14)
    return doc.tobytes(**options)


@pytest.fixture
def quota_error():
    return ServiceError("The Gemini free quota has been reached.", "quota")
