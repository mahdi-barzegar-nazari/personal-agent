"""YouTube Data API v3 (official, stdlib). Read-only: information and links, never the video itself.

Free default quota: 100 searches a day, and 10,000 cheap calls (video, channel, uploads). The keys take turns.
The key goes in a header, not the url, so it cannot end up in a log line.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/youtube/v3"


class YouTubeError(Exception):
    pass


class YouTubeClient:
    def __init__(self, keys, base: str = API, timeout: float = 15):
        self.keys, self.base, self.timeout = list(keys), base, timeout

    def _get(self, endpoint: str, params: dict) -> dict:
        url = f"{self.base}/{endpoint}?{urllib.parse.urlencode(params)}"
        failures = []
        for key in self.keys:
            request = urllib.request.Request(url, headers={"X-goog-api-key": key, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read(2_000_000))
            except urllib.error.HTTPError as exc:
                detail = exc.read(2000).decode("utf-8", "replace")
                if "quota" in detail.lower():
                    failures.append("سهمیه‌ی امروز تموم شده")
                elif exc.code in (400, 401, 403) and ("api key" in detail.lower() or exc.code != 400):
                    failures.append(f"HTTP {exc.code} (کلید یا فعال بودن YouTube Data API v3 رو چک کن)")
                else:
                    raise YouTubeError(f"HTTP {exc.code}") from None
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                failures.append(type(exc).__name__)
        raise YouTubeError("، ".join(dict.fromkeys(failures)) or "no key")

    def search(self, query: str, kind: str = "video", count: int = 6) -> list:
        """Ids of matching videos or channels. Uses the small search quota."""
        found = self._get("search", {"part": "id", "q": query, "type": kind, "maxResults": count})
        return [item["id"][f"{kind}Id"] for item in found.get("items", [])]

    def videos(self, ids: list) -> list:
        if not ids:
            return []
        found = self._get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids)})
        order = {video_id: n for n, video_id in enumerate(ids)}
        return sorted(found.get("items", []), key=lambda item: order.get(item["id"], len(order)))

    def channel(self, channel_id: str = None, handle: str = None):
        params = {"part": "snippet,statistics,contentDetails"}
        params.update({"id": channel_id} if channel_id else {"forHandle": handle})
        items = self._get("channels", params).get("items", [])
        return items[0] if items else None

    def uploads(self, playlist_id: str, count: int = 8, page: str = ""):
        """(video ids newest first, next page token)."""
        params = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": count}
        if page:
            params["pageToken"] = page
        found = self._get("playlistItems", params)
        return [item["contentDetails"]["videoId"] for item in found.get("items", [])], found.get("nextPageToken", "")
