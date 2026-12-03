"""Gemini client: structured JSON output, retries, model fallback, safe errors.

The key travels in a header, never in the URL, so it cannot leak through an
exception message or a log line.
"""
import base64
import copy
import json
import logging
import queue
import re
import threading
import time
from collections import deque

import requests

from ..errors import ServiceError

log = logging.getLogger("factmate.gemini")
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
STALLED = 8    # seconds before a second request starts beside a slow one


class RateLimiter:
    """Sliding one-minute window for one model, shared by every thread."""

    def __init__(self, per_minute):
        self.per_minute = max(1, per_minute)
        self.calls = deque()
        self.lock = threading.Lock()

    def take(self):
        """Use one call and return 0, or return the seconds until one is free."""
        with self.lock:
            now = time.monotonic()
            while self.calls and now - self.calls[0] > 60:
                self.calls.popleft()
            if len(self.calls) < self.per_minute:
                self.calls.append(now)
                return 0
            return 60 - (now - self.calls[0]) + 0.05


class GeminiClient:
    def __init__(self, api_key, models, rpm=14, timeout=45, patience=110):
        self._key = api_key
        self.models = models
        self.timeout = timeout
        self.patience = patience
        self.limiters = {m: RateLimiter(rpm) for m in models}   # Google counts each model separately
        self._resting = {}        # model -> monotonic time when it may be used again
        self._log = []            # one entry per successful call (append is thread safe)
        self.last_model = None

    def fork(self):
        """A client with its own call count that shares rate limits with this one."""
        twin = copy.copy(self)
        twin._log = []
        return twin

    @property
    def calls(self):
        return len(self._log)

    @property
    def configured(self):
        return bool(self._key) and not self._key.startswith("put_your")

    def generate(self, prompt, schema, system=None, images=None, temperature=0.1):
        """Return parsed JSON matching `schema`, trying each model in turn."""
        if not self.configured:
            raise ServiceError("The Gemini API key is missing. Add GEMINI_API_KEY to the .env file and restart.", "not_configured")
        parts = [{"text": prompt}]
        for mime, data in images or []:
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}})
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json", "responseSchema": schema},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        # A model that fails is rested for a while and the next one takes over. If a request
        # stalls, another starts beside it and the first good answer wins.
        deadline = time.monotonic() + self.patience
        failure = ServiceError("Gemini did not respond. Please try again.", "timeout")
        answers, running = queue.SimpleQueue(), []
        started = offline = 0
        next_start = 0.0

        def attempt(model):
            try:
                answers.put((model, self._call(model, body), None))
            except Exception as exc:
                answers.put((model, None, exc))

        while True:
            now = time.monotonic()
            can_start = started < 14 and offline < 3 and now < deadline and len(running) < (1 if images else 3)
            if can_start and now >= next_start:
                model = min(self.models, key=lambda m: (m in running, max(self._resting.get(m, 0) - now, 0)))
                pause = self._resting.get(model, 0) - now
                if pause > 0:
                    next_start = now + pause
                elif wait := self.limiters[model].take():
                    self._resting[model] = now + wait
                else:
                    running.append(model)
                    started += 1
                    threading.Thread(target=attempt, args=(model,), daemon=True).start()
                    next_start = now + STALLED
            if not running and (not can_start or next_start > deadline):
                raise failure
            if can_start and next_start <= now:
                continue
            try:    # every request has its own timeout, so one always reports back
                model, result, error = answers.get(timeout=max(0.02, next_start - time.monotonic()) if can_start else None)
            except queue.Empty:
                continue
            running.remove(model)
            if error is None:
                self._log.append(model)
                self.last_model = model
                return result
            if not isinstance(error, _Unavailable):
                raise error
            failure = error.error
            self._resting[model] = time.monotonic() + error.rest * (1 + started // (len(self.models) + 1))
            offline += failure.code == "network"
            if not running:
                next_start = 0.0

    def _call(self, model, body):
        started = time.monotonic()
        try:
            response = requests.post(ENDPOINT.format(model), headers={"x-goog-api-key": self._key}, json=body, timeout=(6, self.timeout))
        except requests.ConnectTimeout:
            raise _Unavailable(ServiceError("Could not reach Gemini. Check the internet connection.", "network"), 1)
        except requests.Timeout:
            log.warning("%s timed out after %.1fs", model, time.monotonic() - started)
            raise _Unavailable(ServiceError("Gemini took too long to respond. Please try again.", "timeout"), 1)
        except requests.RequestException as exc:
            log.warning("%s connection failed: %s", model, type(exc).__name__)
            raise _Unavailable(ServiceError("Could not reach Gemini. Check the internet connection.", "network"), 2)

        status = response.status_code
        log.info("%s answered %s in %.1fs", model, status, time.monotonic() - started)
        if status == 429:
            log.warning("Gemini quota reached on %s", model)
            quota = ServiceError("The Gemini free quota has been reached. Wait a minute and try again, or try tomorrow if the daily limit is used up.", "quota")
            if "PerDay" in response.text:
                raise _Unavailable(quota, 3600)
            match = re.search(r'"retryDelay":\s*"(\d+)', response.text)
            raise _Unavailable(quota, int(match.group(1)) + 1 if match else 8)
        if status in (401, 403) or (status == 400 and "API key" in response.text):
            raise ServiceError("Gemini rejected the API key. Check GEMINI_API_KEY in the .env file.", "auth")
        if status == 404:
            log.warning("Gemini model %s is unavailable", model)
            raise _Unavailable(ServiceError("The configured Gemini model is no longer available. Update GEMINI_MODEL in the .env file.", "model"), 3600)
        if status >= 500:
            raise _Unavailable(ServiceError("Gemini is overloaded right now. Please try again in a minute.", "overloaded"), 2)
        if status >= 400:
            log.error("Gemini %s on %s: %s", status, model, response.text[:400])
            raise ServiceError("Gemini could not process this request.", "bad_request")

        try:
            data = response.json()
        except ValueError:
            data = {}
        candidate = (data.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought"))
        if not text:
            reason = candidate.get("finishReason") or data.get("promptFeedback", {}).get("blockReason")
            if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
                raise ServiceError("Gemini declined to analyse this content.", "blocked")
            raise _Unavailable(ServiceError("Gemini returned an empty response. Please try again.", "empty"), 1)
        try:
            return json.loads(text)
        except ValueError:
            raise _Unavailable(ServiceError("Gemini returned an unreadable response. Please try again.", "malformed"), 1)


class _Unavailable(Exception):
    """This model cannot answer for `rest` seconds."""

    def __init__(self, error, rest):
        self.error, self.rest = error, rest


# Small helpers for writing response schemas.
def obj(**props):
    return {"type": "OBJECT", "properties": props, "required": list(props)}


def arr(items):
    return {"type": "ARRAY", "items": items}


def enum(*values):
    return {"type": "STRING", "enum": list(values)}


STR = {"type": "STRING"}
INT = {"type": "INTEGER"}
BOOL = {"type": "BOOLEAN"}
