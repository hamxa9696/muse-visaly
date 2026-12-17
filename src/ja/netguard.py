"""Outbound fetches of addresses that came from job postings (Bit 27).

A posting link is untrusted input. Fetching it must never become a request to
this computer or the candidate's local network (SSRF), must stay on https,
must re-check every redirect, and must be size-capped. DNS is resolved and
checked before connecting; a name that rebinds between check and connect is
the documented residual risk (the response is only ever read as text/JSON,
with no credentials attached).
"""

import ipaddress
import re
import socket
import time
import urllib.request
from urllib.error import HTTPError
from urllib.parse import urlsplit

_NUMERIC_HOST = re.compile(r"^(?:0x[0-9a-f]+|[0-9.]+)$", re.IGNORECASE)
_SENSITIVE_HEADERS = {"authorization", "cookie", "proxy-authorization"}


class TruncatedError(ValueError):
    """The response was larger than the caller's limit (never silently cut)."""


def _public_address(host):
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError as error:
        raise ValueError(f"Cannot resolve {host}.") from error
    if not infos:
        raise ValueError(f"Cannot resolve {host}.")
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ValueError(f"Refusing to fetch a non-public address: {host}")


def check_public_https(url, *, resolve=True):
    """The URL, or ValueError: https only, port 443, no credentials, public host."""
    text = str(url or "")
    if any(ord(c) <= 0x20 or c == "\\" for c in text):
        raise ValueError("Only plain https addresses are fetched.")
    parts = urlsplit(text)
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError("Only plain https addresses are fetched.") from error
    if parts.scheme != "https" or not host or parts.username or parts.password \
            or port not in (None, 443):
        raise ValueError("Only plain https addresses are fetched.")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Refusing to fetch a local address.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # inet_aton spellings (2130706433, 0x7f000001, 127.1) are not DNS names
        # a resolver may still read as loopback; never hand them to one.
        if _NUMERIC_HOST.match(host):
            raise ValueError("Refusing to fetch a non-public address.") from None
        if resolve:
            _public_address(host)
    else:
        if not address.is_global:
            raise ValueError("Refusing to fetch a non-public address.")
    return url


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            check_public_https(newurl)
        except ValueError as error:
            raise HTTPError(req.full_url, code, str(error), headers, fp) from error
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and (urlsplit(newurl).hostname or "").lower() != \
                (urlsplit(req.full_url).hostname or "").lower():
            # credentials for one host never travel to another on a redirect
            for name in list(new.headers):
                if name.lower() in _SENSITIVE_HEADERS:
                    del new.headers[name]
            for name in list(new.unredirected_hdrs):
                if name.lower() in _SENSITIVE_HEADERS:
                    del new.unredirected_hdrs[name]
        return new


def fetch_response(url, *, limit, timeout=10, headers=None, opener=None, data=None,
                   allow_truncate=False):
    """(final_url, status, headers, body) for a public https address.

    Redirects are re-checked before they are followed, the whole exchange
    (connect, redirects and body) shares one `timeout` deadline, and a body
    over `limit` raises TruncatedError unless allow_truncate (a page read
    for its first part on purpose). `opener` is injectable for tests; the
    guard still runs on the first and final addresses."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise ValueError("A fetch needs a size limit.")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ValueError("A fetch needs a time limit.")
    check_public_https(url)
    deadline = time.monotonic() + timeout
    request = urllib.request.Request(url, data=data, headers=headers or {})
    open_url = opener or urllib.request.build_opener(_GuardedRedirect).open
    with open_url(request, timeout=timeout) as response:
        final = response.geturl()
        check_public_https(final)
        chunks, size = [], 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Fetching {urlsplit(url).hostname} took too long.")
            # a slow drip must not stretch the deadline one socket read at a time
            raw = getattr(getattr(response, "fp", None), "raw", None)
            sock = getattr(raw, "_sock", None) or getattr(
                getattr(response, "fp", None), "_sock", None)
            if sock is not None:
                try:
                    sock.settimeout(remaining)
                except OSError:
                    pass
            chunk = response.read(min(65536, limit + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > limit:
                if not allow_truncate:
                    raise TruncatedError("Response too large.")
                break
        body = b"".join(chunks)[:limit]
        return final, getattr(response, "status", 200), response.headers, body


def fetch_bytes(url, *, limit, timeout=10, headers=None, opener=None, data=None,
                allow_truncate=False):
    """GET (or POST with `data`) a public https address: (final_url, bytes)."""
    final, _status, _headers, body = fetch_response(
        url, limit=limit, timeout=timeout, headers=headers, opener=opener,
        data=data, allow_truncate=allow_truncate)
    return final, body


def local_endpoint(url, default="http://127.0.0.1:11434"):
    """A local-model endpoint, localhost only (Bit 27).

    OLLAMA_HOST and friends are environment input; a value pointing elsewhere
    would send candidate prompts off this computer under a "local" label.
    Only scheme://localhost[:port] is accepted: a path, query or fragment
    would be spliced into every request the callers build from it."""
    value = str(url or default).strip()
    if any(ord(c) <= 0x20 or c == "\\" for c in value):
        raise ValueError("The local model must run on this computer (localhost only).")
    parts = urlsplit(value)
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError(
            "The local model must run on this computer (localhost only).") from error
    if parts.scheme not in ("http", "https") or parts.username or parts.password \
            or (parts.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1") \
            or parts.path not in ("", "/") or parts.query or parts.fragment \
            or (port is not None and not 1 <= port <= 65535):
        raise ValueError("The local model must run on this computer (localhost only).")
    return value.rstrip("/")
