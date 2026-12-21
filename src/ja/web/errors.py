"""Shared API error shape (bit83 workstream C).

Every shaped error body is::

    {"code": "unknown_application",
     "userMessage": "Unknown application.",
     "detail": "Unknown application."}

``detail`` stays a plain string exactly as before this shape existed,
so older dashboard bundles (and anything reading ``detail``) keep
working unchanged. ``code`` is a stable machine name for tests and
logs; it is never shown to the person. ``userMessage`` is the plain
sentence the dashboard shows. When no separate detail is given,
``detail`` mirrors ``userMessage``.

Pure stdlib: handlers build the HTTP response, this module only
decides the words and the shape.
"""
import re

PLAIN_ERROR = ("Something went wrong in Visaly. Try again. "
               "If it keeps happening, restart Visaly.")
PLAIN_BAD_REQUEST = "That could not be read. Check it and try again."

_CODE = re.compile(r"^[a-z][a-z0-9_.-]*$")


def plain_detail(detail, fallback=PLAIN_BAD_REQUEST):
    """Coerce any error detail to one plain string.

    A string passes through, a list joins its plain parts, a dict
    yields its first plain msg/message/detail/error value, and
    anything empty or unusable becomes ``fallback``. The result is
    never empty when the fallback is not, and never a repr of a
    container.
    """
    if isinstance(detail, str):
        return detail if detail.strip() else fallback
    if isinstance(detail, (list, tuple)):
        parts = [part for part in
                 (plain_detail(item, "") for item in detail) if part]
        return "; ".join(parts) or fallback
    if isinstance(detail, dict):
        for key in ("userMessage", "msg", "message", "detail", "error"):
            if key in detail:
                text = plain_detail(detail[key], "")
                if text:
                    return text
        return fallback
    if detail is None:
        return fallback
    return str(detail).strip() or fallback


def clean_code(code, status=None):
    """A stable machine code, or one derived from the HTTP status."""
    text = str(code or "").strip().lower()
    if _CODE.fullmatch(text):
        return text
    return f"http_{status}" if status else "unknown_error"


def error_body(code, user_message, detail=None, status=None, **extra):
    """The shared shape, with ``detail`` kept backward compatible."""
    message = plain_detail(user_message, PLAIN_ERROR)
    body = {
        "code": clean_code(code, status),
        "userMessage": message,
        # Backward compat: detail is the same plain string older
        # bundles already show, unless a caller passes a plainer one.
        "detail": plain_detail(detail, message) if detail is not None
                  else message,
    }
    body.update(extra)
    return body


class ApiError(Exception):
    """Raise anywhere in a handler; app.py renders ``body()``."""

    def __init__(self, status, code, user_message, detail=None):
        super().__init__(plain_detail(user_message, PLAIN_ERROR))
        self.status = int(status)
        self.code = clean_code(code, self.status)
        self.user_message = plain_detail(user_message, PLAIN_ERROR)
        self.detail = (plain_detail(detail, self.user_message)
                       if detail is not None else self.user_message)

    def body(self, **extra):
        return error_body(self.code, self.user_message, self.detail,
                          status=self.status, **extra)


def raise_error(status, code, user_message, detail=None):
    raise ApiError(status, code, user_message, detail)
