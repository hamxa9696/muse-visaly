"""Getting to the form: consent banners, overlays, Apply routes (Bit 6).

The detector/method shape follows the approach Consent-O-Matic made familiar
(a named consent platform, how to recognise it, how to answer it), but every
selector and pattern here is Visaly's own, written from the platforms' public
behaviour: Consent-O-Matic's repository carries no licence we could verify,
so none of its rules or data are copied.

Policy, unchanged from docs/FORM-FILLING.md and made stricter here: decline
first, always. Reject-all / necessary-only is pressed wherever it exists,
including behind Manage/Customise layers, with optional toggles turned off
before saving. Accept is never a shortcut: it is pressed only when a banner
offers no decline at all *and* is actually blocking the form (covering it or
locking scroll), which is the product's long-standing documented behaviour.
A banner that merely sits in a corner with only an accept is left for the
candidate, and said so. Consent given or refused is remembered per host so
the same banner is not fought on every visit.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

CMP_DETECTORS = (
    ("onetrust", ("onetrust", "optanon")),
    ("cookiebot", ("cookiebot", "cybotcookiebot")),
    ("usercentrics", ("usercentrics", "uc-")),
    ("didomi", ("didomi",)),
    ("trustarc", ("trustarc", "truste", "consent.trustarc")),
    ("sourcepoint", ("sourcepoint", "sp_message", "sp-cc")),
    ("quantcast", ("quantcast", "qc-cmp", "qc-cmp2")),
    ("civic", ("civic", "ccc-", "cookielaw")),
    ("osano", ("osano",)),
    ("termly", ("termly",)),
    ("iubenda", ("iubenda",)),
    ("cookieyes", ("cookieyes", "cky-")),
    ("complianz", ("complianz", "cmplz")),
    ("borlabs", ("borlabs",)),
    ("real-cookie-banner", ("real-cookie-banner", "rcb-")),
    ("axeptio", ("axeptio",)),
    ("tarteaucitron", ("tarteaucitron",)),
    ("klaro", ("klaro",)),
    ("cookie-script", ("cookiescript", "cookie-script")),
    ("consentmanager", ("consentmanager", "cmpbox")),
    ("funding-choices", ("fundingchoices", "fc-consent", "googlefc")),
    ("securiti", ("securiti",)),
    ("ketch", ("ketch", "lanyard")),
    ("transcend", ("transcend", "airgap")),
)

CMP_SELECTORS = (
    "[id*=cookie i], [class*=cookie i], [id*=consent i], [class*=consent i], "
    "[aria-label*=cookie i], [aria-label*=consent i], [id*=gdpr i], [class*=gdpr i], "
    "[id*=onetrust i], [class*=onetrust i], [id*=optanon i], "
    "[id*=cookiebot i], [class*=cookiebot i], [id*=cybot i], "
    "[id*=usercentrics i], [class*=usercentrics i], [id*=didomi i], [class*=didomi i], "
    "[id*=trustarc i], [class*=trustarc i], [id*=truste i], "
    "[id*=sourcepoint i], [class*=sp_message i], [id*=sp_message i], "
    "[class*=qc-cmp i], [id*=quantcast i], [id*=ccc- i], [class*=ccc- i], "
    "[class*=osano i], [id*=osano i], [class*=termly i], [id*=iubenda i], "
    "[class*=cky- i], [class*=cmplz i], [id*=borlabs i], [class*=borlabs i], "
    "[class*=real-cookie-banner i], [id*=axeptio i], [class*=axeptio i], "
    "[id*=tarteaucitron i], [class*=klaro i], [id*=cookiescript i], "
    "[id*=cmpbox i], [class*=fc-consent i], [class*=securiti i], [id*=ketch i]"
)

ROUTE_STOPS = {
    "already_applied": (
        "You have already applied for this job on this site. Visaly has left "
        "that application as it is."),
    "expired": (
        "This job posting has closed. There is no form to fill in any more."),
    "email_apply": (
        "This employer takes applications by email, not through a form. "
        "Send your CV and letter to the address on the posting yourself."),
    "age_gate": (
        "This site asks you to confirm your age first. Answer that yourself: "
        "Visaly fills in the form once it opens."),
    "paywall": (
        "This site puts the job behind a paywall or subscription. Visaly "
        "does not pay or subscribe for you."),
    "geo_wall": (
        "This site will not show the job from your country. Visaly has left "
        "it as it is."),
    "consent_only_accept": (
        "This site's cookie banner offers no way to decline and is covering "
        "the form. Answer it yourself if you agree to its cookies: Visaly "
        "fills in the form once it opens."),
}

_PATTERNS = (
    ("already_applied",
     r"you (have|'ve) (already )?applied|application (already )?(submitted|received|"
     r"on file)|already applied for this (job|position|role)|your application (is|was) "
     r"(submitted|received)|bewerbung (bereits )?(eingereicht|abgeschickt)|"
     r"vous avez deja postule|je hebt al gesolliciteerd"),
    ("expired",
     r"(job|position|vacancy|role|posting|advert|opportunity|requisition)( advert|"
     r" posting)? (you are looking for |you('re| are) looking for )?(has |is |was )?"
     r"(now )?(expired|closed|been filled|been removed|no longer (available|active|"
     r"open|accepting|exists?))|no longer (accepting|taking) applications|"
     r"applications? (are |is )?(now )?closed|(this|the) (job|vacancy|position|advert) "
     r"(is )?(not|no longer) (available|found)|job not found|vacancy not found|"
     r"this job has ended|posting (has )?expired|stelle (ist )?(besetzt|abgelaufen)|"
     r"offre (expiree|pourvue)|vacature (is )?gesloten"),
    ("age_gate",
     r"confirm (that )?you are (over|at least) (18|21)|are you (over|at least) "
     r"(18|21)|age verification|verify your age|you must be (18|21)"),
    ("paywall",
     r"subscribe to (apply|continue|read|view)|subscription required|"
     r"paywall|premium (members|subscribers) only|upgrade to apply"),
    ("geo_wall",
     r"not available in your (country|region)|content (is )?not available in your "
     r"location|access from your country is (blocked|restricted)"),
)

_EMAIL_APPLY = re.compile(
    r"apply (by|via) e-?mail|send your (cv|resume|application) (to|by e-?mail)|"
    r"e-?mail your (cv|resume|application)", re.IGNORECASE)


def cmp_of(*texts):
    """The consent platform a container names, or '' for a generic banner."""
    haystack = " ".join(str(t or "") for t in texts).lower()
    for name, marks in CMP_DETECTORS:
        if any(mark in haystack for mark in marks):
            return name
    return ""


def classify_route(text="", hrefs=()):
    """A route stop a posting page announces, or '' when the way is open.

    Callers pass the main posting text, not page chrome: a similar-jobs rail
    saying a *different* job closed must not park this one."""
    words = re.sub(r"\s+", " ", str(text or "")).lower()
    for kind, pattern in _PATTERNS:
        if re.search(pattern, words):
            return kind
    mailtos = [h for h in hrefs if str(h or "").lower().startswith("mailto:")]
    if mailtos and _EMAIL_APPLY.search(words):
        return "email_apply"
    return ""


def email_of(hrefs=()):
    for href in hrefs:
        href = str(href or "")
        if href.lower().startswith("mailto:"):
            return href[7:].split("?")[0].strip().lower()
    return ""


def _recipe_file(folder, host):
    return Path(folder) / "portal_recipes" / f"{host}.json"


def consent_for(folder, host):
    """'declined' / 'accepted-blocking' / 'left-for-candidate' / ''."""
    if not folder or not host:
        return ""
    try:
        data = json.loads(_recipe_file(folder, host).read_text("utf-8"))
    except (OSError, ValueError):
        return ""
    return str((data.get("consent") or {}).get("outcome") or "")


def remember_consent(folder, host, outcome, cmp_name=""):
    """Keep the banner outcome with the host's recipe. Only what Visaly
    actually pressed or left; never a credential, never an invented choice."""
    if not folder or not host or outcome not in (
            "declined", "accepted-blocking", "left-for-candidate"):
        return
    from . import forms  # noqa: PLC0415 - forms owns the recipe file

    data = forms.load_learned(folder, host) or {
        "host": host, "portal": forms.portal_for(f"https://{host}/")[0], "runs": 0}
    data["consent"] = {"outcome": outcome, "cmp": cmp_name,
                       "at": datetime.now(UTC).isoformat(timespec="seconds")}
    forms._write_private(_recipe_file(folder, host), data)


def host_of(url):
    return (urlsplit(str(url or "")).hostname or "").lower()
