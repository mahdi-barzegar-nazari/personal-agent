"""What the owner sees from YouTube: links to copy, details, thumbnails and a channel's newest videos."""
import logging
import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from core.outgoing import Outgoing
from core.repeat import TEHRAN
from services.youtube import YouTubeError
from utils import jalali

log = logging.getLogger("agent.youtube")

FAILED = "از یوتیوب جواب نگرفتم: {reason}"
NOTHING = "چیزی توی یوتیوب پیدا نکردم. اسم رو دقیق‌تر یا لینک رو بفرست."
OFF = "یوتیوب خاموشه: YOUTUBE_API_KEY رو توی ورسل بذار و دوباره دیپلوی کن."
_VIDEO_ID = re.compile(r"^[\w-]{11}$")
_CHANNEL_ID = re.compile(r"^UC[\w-]{22}$")


def parse_link(url: str):
    """('video', id) | ('channel', id) | ('handle', '@name') for a YouTube address, else None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path = [p for p in parts.path.split("/") if p]
    if host == "youtu.be" and path and _VIDEO_ID.match(path[0]):
        return "video", path[0]
    if host not in ("youtube.com", "music.youtube.com") or not path:
        return None
    if path[0] == "watch":
        video = parse_qs(parts.query).get("v", [""])[0]
        return ("video", video) if _VIDEO_ID.match(video) else None
    if path[0] in ("shorts", "live", "embed") and len(path) > 1 and _VIDEO_ID.match(path[1]):
        return "video", path[1]
    if path[0] == "channel" and len(path) > 1 and _CHANNEL_ID.match(path[1]):
        return "channel", path[1]
    if path[0].startswith("@"):
        return "handle", path[0]
    return None


def duration(text: str) -> str:
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text or "")
    if not match:
        return "?"
    days, hours, minutes, seconds = (int(v or 0) for v in match.groups())
    hours += days * 24
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def when(published: str) -> str:
    try:
        day = datetime.fromisoformat(published).astimezone(TEHRAN).date()
    except (ValueError, TypeError):
        return "نامعلوم"
    year, month, number = jalali.to_jalali(day)
    return f"{number} {jalali.MONTHS[month - 1]} {year} ({day.isoformat()})"


def count(value) -> str:
    return f"{int(value):,}" if str(value or "").isdigit() else "نامعلوم"


def _clean(text: str, limit: int = 200) -> str:
    return " ".join(re.sub(r"[\x00-\x1f`*]", " ", str(text or "")).split())[:limit]


def link_of(video_id: str) -> str:
    return f"https://youtu.be/{video_id}"


class YouTube:
    def __init__(self, client, fetch, send_file):
        self.client, self.fetch, self.send_file = client, fetch, send_file

    def _safely(self, work):
        try:
            return work()
        except (YouTubeError, KeyError, TypeError) as exc:
            log.error("YouTube failed (%s: %s)", type(exc).__name__, exc)
            return [FAILED.format(reason=str(exc)[:160])]

    # ----- views -----
    def _card(self, video: dict) -> list:
        snippet, stats = video["snippet"], video.get("statistics", {})
        url = link_of(video["id"])
        text = (f"🎬 {_clean(snippet['title'])}\n"
                f"📺 {_clean(snippet['channelTitle'])}\n"
                f"📅 {when(snippet.get('publishedAt'))}\n"
                f"👁 {count(stats.get('viewCount'))} بازدید | 👍 {count(stats.get('likeCount'))}\n"
                f"⏱ {duration(video.get('contentDetails', {}).get('duration'))}\n"
                f"{url}")
        rows = [[("📋 کپی لینک", {"copy": url}), ("🖼 تامنیل", f"t:ytthumb:{video['id']}")],
                [("📺 ویدیوهای کانال", f"t:ytch:{snippet['channelId']}"), ("📝 توضیحات", f"t:ytdesc:{video['id']}")]]
        return [Outgoing(text, rows=rows)]

    def _list(self, title: str, videos: list, more=None) -> list:
        lines, rows = [title, ""], []
        for number, video in enumerate(videos, 1):
            snippet = video["snippet"]
            lines.append(f"{number}. {_clean(snippet['title'], 120)}\n"
                         f"{_clean(snippet['channelTitle'], 40)} | {when(snippet.get('publishedAt'))} | "
                         f"{count(video.get('statistics', {}).get('viewCount'))} بازدید\n{link_of(video['id'])}\n")
            rows.append([(f"📋 کپی لینک {number}", {"copy": link_of(video["id"])}),
                         (f"ℹ️ مشخصات {number}", f"t:ytv:{video['id']}")])
        if more:
            rows.append([more])
        return [Outgoing("\n".join(lines), rows=rows)]

    # ----- what the owner asks for -----
    def video(self, video_id: str) -> list:
        def work():
            found = self.client.videos([video_id])
            return self._card(found[0]) if found else [NOTHING]
        return self._safely(work)

    def search(self, query: str) -> list:
        def work():
            videos = self.client.videos(self.client.search(query, "video"))
            return self._list(f"🔎 یوتیوب: {_clean(query)}", videos) if videos else [NOTHING]
        return self._safely(work)

    def channel(self, channel_id: str = None, handle: str = None, name: str = None, page: str = "") -> list:
        """A channel by id, @handle or a name to search for, with its newest videos."""
        def work():
            others = []
            wanted = channel_id
            if not wanted and not handle:
                found = self.client.search(name, "channel", 3)
                if not found:
                    return [NOTHING]
                wanted, others = found[0], found[1:]
            info = self.client.channel(wanted, handle)
            if not info:
                return [NOTHING]
            ids, following = self.client.uploads(info["contentDetails"]["relatedPlaylists"]["uploads"], page=page)
            stats = info.get("statistics", {})
            title = (f"📺 {_clean(info['snippet']['title'])}\n"
                     f"{count(stats.get('subscriberCount'))} دنبال‌کننده | {count(stats.get('videoCount'))} ویدیو\n"
                     f"https://www.youtube.com/channel/{info['id']}\n"
                     f"{'ویدیوهای قدیمی‌تر' if page else 'آخرین ویدیوها'}:")
            data = f"t:ytch:{info['id']}:{following}"
            more = ("▶ قدیمی‌ترها", data) if following and len(data) <= 64 else None
            reply = self._list(title, self.client.videos(ids), more)
            if others:  # the name may match several channels: let the owner pick another one
                picks = [self.client.channel(other) for other in others]
                reply.append(Outgoing("کانال دیگه‌ای منظورت بود؟", rows=[
                    [(_clean(item["snippet"]["title"], 40), f"t:ytch:{item['id']}")] for item in picks if item]))
            return reply
        return self._safely(work)

    def open_link(self, url: str):
        """The reply for a YouTube address, or None if it is something else."""
        found = parse_link(url)
        if not found:
            return None
        kind, value = found
        if kind == "video":
            return self.video(value)
        return self.channel(channel_id=value) if kind == "channel" else self.channel(handle=value)

    # ----- buttons -----
    def _thumbnail(self, video_id: str) -> list:
        def work():
            found = self.client.videos([video_id])
            if not found:
                return [NOTHING]
            images = found[0]["snippet"].get("thumbnails", {})
            best = max(images.values(), key=lambda item: item.get("width", 0))["url"]
            try:
                data = self.fetch(best, 10 * 1024 * 1024)[0]
                self.send_file(data, f"{video_id}.jpg", _clean(found[0]["snippet"]["title"]))
            except Exception as exc:
                log.error("Could not send a thumbnail (%s: %s)", type(exc).__name__, exc)
                return [f"تامنیل رو نتونستم بفرستم؛ لینکش: {best}"]
            return ["✅ تامنیل رو فرستادم."]
        return self._safely(work)

    def _description(self, video_id: str) -> list:
        def work():
            found = self.client.videos([video_id])
            if not found:
                return [NOTHING]
            text = found[0]["snippet"].get("description", "").strip()
            return [f"📝 {_clean(found[0]['snippet']['title'])}\n\n{text or 'توضیحی نداره.'}"]
        return self._safely(work)

    def press(self, data: str):
        """Messages for a YouTube button, or None if the button is not ours."""
        match = re.fullmatch(r"t:yt(v|thumb|desc|ch):([\w-]{11}|UC[\w-]{22})(?::([\w-]{1,40}))?", data or "")
        if not match:
            return None
        action, value, page = match.groups()
        if action == "ch":
            return self.channel(channel_id=value, page=page or "")
        return {"v": self.video, "thumb": self._thumbnail, "desc": self._description}[action](value)
