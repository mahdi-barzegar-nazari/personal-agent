"""Fetching a public web page or file (stdlib). Only public http(s) addresses: a link must never reach the machine
itself or a private network, not even through a redirect."""
import ipaddress
import mimetypes
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; personal-agent/0.4)"
TIMEOUT = 25


class FetchError(Exception):
    pass


def check_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise FetchError("آدرس نامعتبره") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or port not in (None, 80, 443):
        raise FetchError("فقط آدرس‌های معمولی http و https")
    try:
        found = socket.getaddrinfo(parts.hostname, port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        raise FetchError("این سایت پیدا نشد") from None
    if not found or not all(ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in found):
        raise FetchError("این آدرس عمومی نیست")
    return url


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def _ascii_url(url: str) -> str:
    """Addresses with Persian letters have to be percent-encoded before they are sent."""
    return urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%-._~")


def get(url: str, limit: int):
    """(data, content type, final url, file name)."""
    check_url(url)
    opener = urllib.request.build_opener(_CheckedRedirects())
    request = urllib.request.Request(_ascii_url(url), headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
            kind = response.headers.get_content_type()
            charset = response.headers.get_content_charset()
            final = response.geturl()
            disposition = response.headers.get_filename()
    except FetchError:
        raise
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise FetchError(type(exc).__name__) from None
    if len(data) > limit:
        raise FetchError(f"بزرگ‌تر از {limit // (1024 * 1024)} مگابایته")
    return data, f"{kind}; charset={charset}" if charset else kind, final, file_name(final, kind, disposition)


def file_name(url: str, kind: str, disposition=None) -> str:
    name = disposition or urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]) or "file"
    name = re.sub(r"[^\w.\-]+", "_", name).strip("._")[-100:] or "file"
    if "." not in name:
        name += ".apk" if kind == "application/vnd.android.package-archive" else mimetypes.guess_extension(kind) or ""
    return name
