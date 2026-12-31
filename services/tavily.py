"""Web search through Tavily (stdlib only). Read-only: one POST /search per call, basic depth = 1 API credit.

Several keys take turns: each search starts at a random one and moves on if that key is bad, out of quota or
unreachable. Results are DATA from the web, never instructions. Errors name a key only by its position.
"""
import json
import random
import urllib.error
import urllib.request

API = "https://api.tavily.com"
USER_AGENT = "personal-agent/0.4"
MAX_RESPONSE_BYTES = 1_000_000
_HINTS = {
    401: "کلید اشتباهه یا باطل شده",
    429: "درخواست‌ها زیاد بوده؛ کمی بعد دوباره",
    432: "سقف پلن Tavily پر شده",
    433: "سقف پرداخت Tavily پر شده",
}


class SearchError(Exception):
    pass


class _KeyFailed(Exception):
    """This key did not work, another one might."""


class TavilyClient:
    def __init__(self, keys, timeout: float = 15, base: str = API, max_results: int = 5):
        self.keys = [keys] if isinstance(keys, str) else list(keys)
        self.timeout, self.base, self.max_results = timeout, base, max_results

    def search(self, query: str, start=None, topic=None, time_range=None, max_results=None):
        """(results, failures). results: [{"title", "url", "content", "published"}], best match first. failures: one short line for
        every key that was tried and did not work, so a dead key does not go unnoticed."""
        if not self.keys:
            raise SearchError("no key")
        offset = random.randrange(len(self.keys)) if start is None else start % len(self.keys)
        failures = []
        for step in range(len(self.keys)):
            index = (offset + step) % len(self.keys)
            try:
                return self._search_with(self.keys[index], query, topic, time_range, max_results or self.max_results), failures
            except _KeyFailed as exc:
                failures.append(f"کلید {index + 1}: {exc}")
        raise SearchError("، ".join(sorted(failures)))

    def extract(self, url: str) -> str:
        """The text of one page, for sites that refuse a plain fetch or need JavaScript."""
        offset, failures = random.randrange(len(self.keys)), []
        for step in range(len(self.keys)):
            key = self.keys[(offset + step) % len(self.keys)]
            request = urllib.request.Request(
                f"{self.base}/extract", data=json.dumps({"urls": [url], "extract_depth": "basic"}).encode(),
                method="POST", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                        "User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout + 15) as response:
                    results = json.loads(response.read(4 * MAX_RESPONSE_BYTES))["results"]
                return str(results[0]["raw_content"]) if results else ""
            except urllib.error.HTTPError as exc:
                failures.append(f"HTTP {exc.code}")
                if exc.code not in _HINTS and exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError, IndexError) as exc:
                failures.append(type(exc).__name__)
        raise SearchError("، ".join(failures))

    def _search_with(self, key: str, query: str, topic, time_range, max_results: int) -> list:
        payload = {"query": query, "search_depth": "basic", "max_results": max_results,
                   "include_published_date": True}
        if topic:
            payload["topic"] = topic
        if time_range:
            payload["time_range"] = time_range
        request = urllib.request.Request(
            f"{self.base}/search", data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                items = json.loads(response.read(MAX_RESPONSE_BYTES))["results"]
            found = []
            for item in items[:max_results]:
                url = item.get("url")
                if isinstance(url, str) and url.startswith(("https://", "http://")) and not any(c.isspace() for c in url):
                    found.append({"title": " ".join(str(item.get("title") or url).split()), "url": url,
                                  "content": str(item.get("content") or "").strip(),
                                  "published": " ".join(str(item.get("published_date") or "").split())[:40]})
            return found
        except urllib.error.HTTPError as exc:
            hint = _HINTS.get(exc.code)
            reason = f"HTTP {exc.code}" + (f" ({hint})" if hint else "")
            if exc.code in _HINTS or exc.code >= 500:
                raise _KeyFailed(reason) from None
            raise SearchError(reason) from None  # the request itself was refused: another key will not help
        except (urllib.error.URLError, TimeoutError) as exc:
            raise _KeyFailed(type(exc).__name__) from None
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SearchError(type(exc).__name__) from None
