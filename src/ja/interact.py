"""Human-shaped interaction and network resilience (Bit 21).

Legitimate natural interaction only: scroll a control into view before
pressing it, hover/focus first, type short answers at a plausible
cadence, wait for the page to settle. No fingerprint spoofing, no
CAPTCHA evasion, no proxy or identity rotation -- an explicit block or
robot check is still respected and parked (Bits 19/20).

Network: transient connection failures get a small bounded retry with
backoff; a site that answers 429/503 with Retry-After is honoured, not
retried through; DNS/TLS failures park in plain words; the fill
session is kept so a dropped connection resumes instead of restarting.
The walker stays sequential -- one form, one request stream at a time
(Bit 19 pacing) -- and browser caching is left to the browser.
"""

import re
import time
from email.utils import parsedate_to_datetime

# ---------------------------------------------------------------- typing

def typing_delay(value):
    """Per-key delay (ms) for press_sequentially, or None to set the
    value in one go. Short answers type at a plausible cadence; long
    written answers are pasted-like (people paste essays too) so quick
    fields stay quick and essays never crawl. Total added time for a
    typical short field is a few hundred milliseconds at most."""
    n = len(value or "")
    if n == 0:
        return None
    if n <= 24:
        return 14
    if n <= 60:
        return 7
    if n <= 140:
        return 3
    return None


def approach(control, *, focus=False):
    """Scroll a control into view and hover/focus it before acting, the
    way a person reaches a box. Every step is best-effort: a control
    that cannot be hovered (hidden input, styled radio) is still acted
    on by the caller exactly as before."""
    try:
        control.scroll_into_view_if_needed(timeout=3000)
    except Exception:  # noqa: BLE001 - off-screen controls still fill
        pass
    try:
        control.hover(timeout=1500)
    except Exception:  # noqa: BLE001 - hover is manners, not a condition
        pass
    if focus:
        try:
            control.focus(timeout=1500)
        except Exception:  # noqa: BLE001
            pass


def natural_click(control, timeout=5000):
    approach(control)
    control.click(timeout=timeout)


def type_value(control, value, timeout=5000):
    """Focus, then type at a plausible cadence (short) or set (long).
    Clears first so a retry never doubles the text."""
    approach(control, focus=True)
    delay = typing_delay(value)
    if delay is None:
        control.fill(value, timeout=timeout)
        return
    try:
        control.fill("", timeout=timeout)
    except Exception:  # noqa: BLE001 - some editors refuse clearing
        pass
    try:
        control.press_sequentially(
            value, delay=delay, timeout=max(timeout, len(value) * delay + 3000))
    except AttributeError:  # a control without key events: set it plainly
        control.fill(value, timeout=timeout)


# ---------------------------------------------------------------- network

_TRANSIENT = re.compile(
    r"ERR_NETWORK_CHANGED|ERR_CONNECTION_(RESET|CLOSED|ABORTED|REFUSED)|"
    r"ERR_TIMED_OUT|ERR_EMPTY_RESPONSE|ERR_SOCKET_NOT_CONNECTED|"
    r"ERR_INTERNET_DISCONNECTED|net::ERR_FAILED|Navigation timeout|Timeout \d+ms exceeded",
    re.I)
_PARK = (
    ("dns", re.compile(r"ERR_NAME_NOT_RESOLVED|ERR_DNS", re.I),
     "Visaly could not find that site's address -- the link may be wrong "
     "or the site is down. Your answers are kept; open the job yourself "
     "to check the link."),
    ("tls", re.compile(r"ERR_CERT|ERR_SSL|ERR_TLS", re.I),
     "That site's security certificate did not check out, so Visaly "
     "stopped rather than fill a form it cannot trust. Your answers "
     "are kept."),
    ("offline", re.compile(r"ERR_INTERNET_DISCONNECTED|ERR_NETWORK_IO_SUSPENDED", re.I),
     "The connection dropped. Your answers are kept and Visaly resumes "
     "this form when you are back online."),
)


def classify_network_error(message):
    """'transient' (bounded retry), 'dns'/'tls'/'offline' (park plain),
    or None (not a network error we recognise)."""
    text = str(message or "")
    for kind, pattern, _words in _PARK:
        if pattern.search(text):
            # a dropped connection is worth one bounded retry first
            if kind == "offline":
                return "transient"
            return kind
    if _TRANSIENT.search(text):
        return "transient"
    return None


def park_words(kind):
    for name, _pattern, words in _PARK:
        if name == kind:
            return words
    return ("The connection to that site failed. Your answers are kept; "
            "open the job again to carry on.")


def backoff_seconds(attempt, retry_after=None):
    """Bounded exponential backoff; a site's own Retry-After always
    wins and is never shortened."""
    base = min(30.0, 2.0 ** attempt)  # 2, 4, 8 ... capped
    if retry_after is not None:
        return max(base, float(retry_after))
    return base


def retry_after_seconds(headers, now=None):
    """Retry-After as seconds (delta or HTTP-date), or None."""
    if not headers:
        return None
    value = None
    for key, item in dict(headers).items():
        if key.lower() == "retry-after":
            value = item
            break
    if value is None:
        return None
    value = str(value).strip()
    if value.isdigit():
        return int(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    stamp = when.timestamp()
    return max(0, int(stamp - (now if now is not None else time.time())))


def goto_resilient(page, url, *, attempts=3, sleep=time.sleep, timeout=30_000):
    """Navigate with bounded transient retry. Returns the response.
    429/503 raises RATE_LIMITED carrying Retry-After (honoured by
    Bit 20 spacing, never retried through here); DNS/TLS raise
    NETWORK_PARK with plain words; exhausting transient retries raises
    NETWORK_PARK offline words so the session parks and resumes."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            response = page.goto(url, wait_until="domcontentloaded",
                                 timeout=timeout if attempt == 1 else 75_000)
        except Exception as error:  # noqa: BLE001 - classified below
            kind = classify_network_error(error)
            if kind in ("dns", "tls"):
                raise ValueError(f"NETWORK_PARK[{kind}]: {park_words(kind)}") from error
            if kind == "transient" and attempt < attempts:
                # a timeout may still have landed on the page
                if "Timeout" in str(error) and str(getattr(page, "url", "")).startswith("https://"):
                    return None
                sleep(backoff_seconds(attempt))
                last = error
                continue
            if kind == "transient":
                raise ValueError(f"NETWORK_PARK[offline]: {park_words('offline')}") from error
            raise
        status = getattr(response, "status", None)
        if status in (429, 503):
            headers = {}
            try:
                headers = response.headers or {}
            except Exception:  # noqa: BLE001
                headers = {}
            wait = retry_after_seconds(headers)
            raise ValueError(
                "RATE_LIMITED: rate limit -- too many requests; this site "
                "asked Visaly to slow down"
                + (f" and wait {wait} seconds" if wait else "")
                + ". Visaly is waiting instead of pushing.")
        return response
    raise ValueError(f"NETWORK_PARK[offline]: {park_words('offline')}") from last
