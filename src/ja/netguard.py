"""Outbound fetches of addresses that came from job postings (Bit 27).

A posting link is untrusted input. Fetching it must never become a request to
this computer or the candidate's local network (SSRF), must stay on https,
must re-check every redirect, and must be size-capped. DNS is resolved and
checked before connecting; a name that rebinds between check and connect is
the documented residual risk (the response is only ever read as text/JSON,
with no credentials attached).
"""

import ipaddress
import socket
import urllib.request
from urllib.error import HTTPError
from urllib.parse import urlsplit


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
    """The URL, or ValueError: https only, no credentials, public host only."""
    parts = urlsplit(str(url or ""))
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise ValueError("Only plain https addresses are fetched.")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Refusing to fetch a local address.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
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
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_bytes(url, *, limit, timeout=10, headers=None, opener=None):
    """GET a public https address, redirects re-checked, body capped.

    Returns (final_url, bytes). `opener` is injectable for tests; the guard
    still runs on the first address."""
    check_public_https(url)
    request = urllib.request.Request(url, headers=headers or {})
    open_url = opener or urllib.request.build_opener(_GuardedRedirect).open
    with open_url(request, timeout=timeout) as response:
        final = response.geturl()
        check_public_https(final)
        return final, response.read(limit + 1)[:limit]


def local_endpoint(url, default="http://127.0.0.1:11434"):
    """A local-model endpoint, localhost only (Bit 27).

    OLLAMA_HOST and friends are environment input; a value pointing elsewhere
    would send candidate prompts off this computer under a "local" label."""
    value = str(url or default).rstrip("/")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or parts.username or parts.password \
            or (parts.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("The local model must run on this computer (localhost only).")
    return value
