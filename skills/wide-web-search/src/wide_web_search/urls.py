"""Validate outbound links and group only conservative URL equivalents."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import quote, unquote_plus, urlsplit, urlunsplit

TRACKING = frozenset(("fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "msclkid", "igshid"))
SIGNED = frozenset(("signature", "sig", "x-amz-signature", "x-goog-signature", "token"))
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def domain(value: str) -> str:
    if not isinstance(value, str) or len(value) > 255:
        return ""
    try:
        host = value.lower().rstrip(".").encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global or ip.is_multicast:
            return ""
        return host
    except ValueError:
        pass
    labels = host.split(".")
    if (
        len(labels) < 2
        or len(host) > 253
        or labels[-1].isdigit()
        or labels[-1] in ("local", "localhost", "internal", "lan", "home", "onion")
        or not all(LABEL.fullmatch(x) for x in labels)
    ):
        return ""
    return host


def safe_url(url: str) -> str:
    """Only HTTP(S) links are printable. This function does not perform DNS or fetch."""
    if (
        not isinstance(url, str)
        or not 1 <= len(url) <= 4096
        or re.search(r"[\s\\<>\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", url)
    ):
        return ""
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in ("http", "https")
            or parts.username is not None
            or parts.password is not None
        ):
            return ""
        host = domain(parts.hostname or "")
        if not host:
            return ""
        netloc = f"[{host}]" if ":" in host else host
        if parts.port is not None and parts.port != (443 if parts.scheme == "https" else 80):
            if parts.port == 0:
                return ""
            netloc += ":" + str(parts.port)
        return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, parts.fragment))
    except (UnicodeError, ValueError):
        return ""


def canonical(url: str) -> str:
    """Keep path case, signed parameters, fragments and the order of meaningful arguments."""
    link = safe_url(url)
    if not link:
        return ""
    parts = urlsplit(link)
    pairs = parts.query.split("&") if parts.query else []
    keys = [unquote_plus(pair.split("=", 1)[0]).casefold() for pair in pairs]
    if not SIGNED.intersection(keys):
        pairs = [
            p
            for p, k in zip(pairs, keys, strict=True)
            if k not in TRACKING and not k.startswith("utm_")
        ]
    if parts.netloc in ("doi.org", "dx.doi.org") and parts.path.startswith("/10."):
        parts = parts._replace(scheme="https", netloc="doi.org", path=parts.path.lower())
    return urlunsplit(parts._replace(query="&".join(pairs)))


def hostname(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def allowed_path(url: str, hosts: set[str]) -> str:
    link = safe_url(url)
    if not link:
        return ""
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.netloc not in hosts or parts.query:
        return ""
    if re.search(
        r"\.(pdf|zip|gz|mp[34]|jpe?g|webp|gif|png|svg|exe|dmg|csv|docx?)$", parts.path, re.I
    ):
        return ""
    return urlunsplit(
        ("https", parts.netloc, quote(parts.path, safe="/%-._~!$&'()*+,;=:@"), "", "")
    )

def allowed_map(url: str, hosts: set[str]) -> str:
    """Public sitemap paths may name a gzip file. Never relax the HTML reader."""
    link = safe_url(url)
    if not link or "?" in url or "#" in url:
        return ""
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.netloc not in hosts:
        return ""
    if parts.path.lower().endswith(".gz"):
        return urlunsplit(
            ("https", parts.netloc, quote(parts.path, safe="/%-._~!$&'()*+,;=:@"), "", "")
        )
    return allowed_path(link, hosts)


def allowed_pdf(url: str, hosts: set[str] | frozenset[str]) -> str:
    """A public PDF on one explicitly chosen host. Fragments select pages, never hosts."""
    link = canonical(url)
    if not link:
        return ""
    parts = urlsplit(link)
    if (
        parts.scheme != "https" or parts.netloc not in hosts or parts.query
        or not parts.path.lower().endswith(".pdf")
    ):
        return ""
    return urlunsplit(
        ("https", parts.netloc, quote(parts.path, safe="/%-._~!$&'()*+,;=:@"), "", "")
    )
