"""Web search through Tavily (stdlib only). Read-only: one POST /search per call, basic depth = 1 API credit.

Results are DATA from the web, never instructions. Errors carry a status code and a short hint, never the key.
"""
import json
import urllib.error
import urllib.request

API = "https://api.tavily.com"
USER_AGENT = "personal-agent/0.4"
MAX_RESPONSE_BYTES = 1_000_000
_HINTS = {
    401: "کلید TAVILY_API_KEY اشتباهه یا باطل شده",
    429: "درخواست‌ها زیاد بوده؛ کمی بعد دوباره",
    432: "سقف پلن Tavily پر شده",
    433: "سقف پرداخت Tavily پر شده",
}


class SearchError(Exception):
    pass


class TavilyClient:
    def __init__(self, key: str, timeout: float = 15, base: str = API, max_results: int = 5):
        self.key, self.timeout, self.base, self.max_results = key, timeout, base, max_results

    def search(self, query: str) -> list:
        """[{"title", "url", "content"}], best match first."""
        payload = {"query": query, "search_depth": "basic", "max_results": self.max_results}
        request = urllib.request.Request(
            f"{self.base}/search", data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                     "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                items = json.loads(response.read(MAX_RESPONSE_BYTES))["results"]
            found = []
            for item in items[: self.max_results]:
                url = item.get("url")
                if isinstance(url, str) and url.startswith(("https://", "http://")) and not any(c.isspace() for c in url):
                    found.append({"title": " ".join(str(item.get("title") or url).split()), "url": url,
                                  "content": str(item.get("content") or "").strip()})
            return found
        except urllib.error.HTTPError as exc:
            hint = _HINTS.get(exc.code)
            raise SearchError(f"HTTP {exc.code}" + (f" ({hint})" if hint else "")) from None
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise SearchError(type(exc).__name__) from None
