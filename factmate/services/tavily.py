"""Tavily live web search."""
import copy
import logging
import time

import requests

from ..errors import ServiceError

log = logging.getLogger("factmate.tavily")

# Feeds that show little or no readable text without signing in, plus shop listings.
# They crowd out real articles and cannot be quoted or checked.
EXCLUDED = ["instagram.com", "tiktok.com", "facebook.com", "pinterest.com", "linkedin.com", "x.com", "twitter.com",
            "threads.net", "youtube.com", "answers.com", "aliexpress.com", "amazon.com", "etsy.com"]


class TavilyClient:
    def __init__(self, api_key, timeout=40):
        self._key = api_key
        self.timeout = timeout
        self._log = []

    def fork(self):
        twin = copy.copy(self)
        twin._log = []
        return twin

    @property
    def calls(self):
        return len(self._log)

    @property
    def configured(self):
        return bool(self._key) and not self._key.startswith("put_your")

    def search(self, query, max_results=8):
        """Return [{title, url, content, raw, score, published}]."""
        if not self.configured:
            raise ServiceError("The Tavily API key is missing. Add TAVILY_API_KEY to the .env file and restart.", "not_configured")
        body = {"query": query[:390], "search_depth": "basic", "max_results": max_results,
                "include_answer": False, "include_raw_content": "text", "exclude_domains": EXCLUDED}
        error = None
        for attempt in range(3):
            if attempt:
                time.sleep(1.5 * attempt)
            started = time.monotonic()
            try:
                response = requests.post("https://api.tavily.com/search", json=body, timeout=(10, self.timeout),
                                         headers={"Authorization": f"Bearer {self._key}"})
            except requests.Timeout:
                log.warning("Search timed out after %.1fs", time.monotonic() - started)
                error = ServiceError("Web search took too long to respond.", "timeout")
                continue
            except requests.RequestException:
                error = ServiceError("Could not reach the web search service. Check the internet connection.", "network")
                continue
            log.info("Search answered %s in %.1fs", response.status_code, time.monotonic() - started)
            if response.status_code == 429 or response.status_code >= 500:
                error = ServiceError("The web search service is busy. Please try again shortly.", "busy")
                continue
            if response.status_code == 401:
                raise ServiceError("Tavily rejected the API key. Check TAVILY_API_KEY in the .env file.", "auth")
            if response.status_code in (432, 433):
                raise ServiceError("The Tavily search quota for this month is used up.", "quota")
            if response.status_code >= 400:
                log.error("Tavily %s: %s", response.status_code, response.text[:300])
                raise ServiceError("The web search service could not process this query.", "bad_request")
            self._log.append(query)
            return [{"title": (r.get("title") or r["url"]).strip(), "url": r["url"],
                     "content": r.get("content") or "", "raw": (r.get("raw_content") or "")[:40000],
                     "score": float(r.get("score") or 0), "published": r.get("published_date")}
                    for r in response.json().get("results", []) if str(r.get("url", "")).startswith(("http://", "https://"))]
        raise error
