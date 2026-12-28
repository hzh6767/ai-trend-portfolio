"""Small bounded HTTP transport for the provider catalog."""

from __future__ import annotations

import http.client
import io
import re
import ssl
import time
import zlib
from email.utils import parsedate_to_datetime
from gzip import GzipFile
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .model import RequestSpec

AGENT = f"WideWebSearch/{__version__} (+https://github.com/hzh6767/ai-trend-portfolio)"
MAX_BYTES = 3 * 1024 * 1024


class FetchError(Exception):
    """Describe a failed request without exposing its URL, response body or credentials."""

    def __init__(self, reason: str, *, retryable=False, stop=False, delay=0.0):
        super().__init__(reason)
        self.reason, self.retryable, self.stop, self.delay = reason, retryable, stop, delay


class NoFollowHTML(bytes):
    """The publisher permits page text but disallows link discovery."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials or search text to an unexpected target.
        return None


def retry_seconds(value: str) -> float:
    try:
        if value.isascii() and value.isdigit():
            return float(min(86400, int(value)))
        target = parsedate_to_datetime(value)
        return min(86400.0, max(0.0, target.timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError, AttributeError, OSError):
        return 0.0


def read_bounded(response, size=MAX_BYTES) -> bytes:
    data = response.read(size + 1)
    if len(data) > size:
        raise FetchError("response_too_large")
    encoding = (response.headers.get("Content-Encoding") or "identity").lower()
    if encoding == "gzip":
        with GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = stream.read(size + 1)
        if len(data) > size:
            raise FetchError("response_too_large")
    elif encoding not in ("", "identity"):
        raise FetchError("unsupported_encoding")
    return data


def publisher_restricts_excerpts(value: str) -> bool:
    return bool(
        re.search(r"\b(?:nosnippet|noindex|none|noai|noarchive)\b|max-snippet:\s*\d+", value, re.I)
    )


def fetch(
    spec: RequestSpec, timeout: float, *, types: tuple[str, ...] = (), size=MAX_BYTES,
    discovery=False,
) -> bytes:
    if not spec.url.startswith("https://"):
        raise FetchError("insecure_endpoint", stop=True)
    request = Request(
        spec.url,
        headers={
            "User-Agent": AGENT,
            "Accept-Encoding": "identity",
            "Accept": "*/*",
            **spec.headers,
        },
        data=spec.body,
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            if response.status == 202:
                raise FetchError("challenge_or_pending", stop=True)
            if response.status != 200:
                raise FetchError(f"http_{response.status}")
            options = ""
            if discovery or any(t in types for t in ("text/html", "application/rss+xml", "application/pdf")):
                options = ",".join(response.headers.get_all("X-Robots-Tag", []))
                if publisher_restricts_excerpts(options) or (
                    discovery and re.search(r"\bnofollow\b", options, re.I)
                ):
                    raise FetchError("publisher_restriction")
            if types and response.headers.get_content_type().lower() not in types:
                raise FetchError("unsupported_content_type")
            raw = read_bounded(response, size)
            if "text/html" in types and re.search(r"\bnofollow\b", options, re.I):
                return NoFollowHTML(raw)
            return raw
    except HTTPError as exc:
        with exc:
            delay = retry_seconds(exc.headers.get("Retry-After", "") if exc.headers else "")
            if exc.code == 429 or (exc.code == 403 and delay):
                raise FetchError("rate_limited", stop=True, delay=delay) from None
            raise FetchError(
                f"http_{exc.code}",
                retryable=exc.code in (408, 500, 502, 503, 504),
                stop=exc.code in (401, 403, 451) or 300 <= exc.code < 400,
                delay=delay,
            ) from None
    except (ssl.SSLError, ssl.CertificateError):
        raise FetchError("tls_error", stop=True) from None
    except TimeoutError:
        raise FetchError("timeout", retryable=True) from None
    except URLError as exc:
        if isinstance(exc.reason, ssl.SSLError):
            raise FetchError("tls_error", stop=True) from None
        raise FetchError("network_error", retryable=True) from None
    except (http.client.HTTPException, OSError, EOFError, UnicodeError, ValueError, zlib.error):
        raise FetchError("transport_error", retryable=True) from None
