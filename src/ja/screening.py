"""Screening questions: answer bank → profile rules → model → park.

Resolution order for every unanswered form field:
1. Sensitive questions (gender, ethnicity, disability, ...) never reach a model. They use the
   candidate's standing answer, else a "prefer not to say" option, else the field is parked.
2. The candidate's answer bank (questions answered before, keyed by normalised label).
3. Profile rules (identity, contact, location, work authorisation, notice, salary,
   total years of experience, languages, source, cover letter text, privacy notices).
4. One batched model call per application for what is left: small tier for short fields,
   standard tier when an open-ended textarea is included. Answers are validated in code.
5. Anything still unresolved and required parks the application.
"""

import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from . import adjacent, desktop, fieldkind, hosts, infer, stage, structure, understand, values
from . import questions
from .db import transaction
from .portal import input_key

BANK_FILE = "answer_bank.json"
PREFER_NOT = re.compile(
    r"prefer not|decline|do not wish|don.t wish|rather not|not to (?:say|disclose|answer)|"
    r"je ne souhaite pas|keine angabe|zeg ik liever niet",
    re.IGNORECASE,
)
SENSITIVE = {
    "gender": r"\bgender\b|\bsex\b|genre|geschlecht|geslacht",
    "pronouns": r"pronoun",
    "ethnicity": r"ethnic|\brace\b|racial|origine|hispanic|latin[oax]",
    "disability": r"disab|handicap|behinderung|beperking",
    "veteran": r"veteran|armed forces|military service",
    "sexual_orientation": r"sexual orientation|\blgbt",
    "religion": r"religio|belief",
    "age": r"\bage\b|date of birth|birth date|geburtsdatum|date de naissance",
    "marital_status": r"marital|married|civil status",
    "caring": r"caring responsib|\bcarer\b|care for (a|an|any) ",
}
ASKING = r"^(?:what is |what s |please (?:enter |give |provide |type )?)?(?:your )?(?:legal |preferred )?"
RULES = [
    # a typed name or initials that sign a declaration: only with the candidate's leave
    ("declaration", r"\binitial(l)?ing\b|\b(your|with) initials\b|^initials$|e ?signature|electronic signature|"
                    r"type your (full )?(legal )?name (below|here|to)|\bsign(ing)? (below|here)\b"),
    ("first_name", ASKING + r"(first|given|fore) ?name$|" + ASKING + r"name$(?<=preferred name)|"
                   r"^pr[eé]nom$|^vorname$|^voornaam$"),
    (
        "last_name",
        ASKING + r"(last|family|sur) ?name$|^nom( de famille)?$|^nachname$|^achternaam$",
    ),
    ("full_name", ASKING + r"(full )?name$|^naam$"),
    ("website", ASKING + r"(personal )?(web ?site|portfolio|home ?page|blog)( url| link| address)?$"),
    ("email", r"e ?mail"),
    # the country part of a phone number: a list of "+92" or "Pakistan (+92)" choices
    ("phone_country", r"\b(country|calling|dial(l?ing)?) (phone )?code\b|\bphone (country|prefix)\b|"
                      r"\bcountry phone code\b"),
    # the number itself, not its extension, kind or country code (Workday asks all four)
    ("phone", r"^(?!.*\b(extension|ext|device|type|country|code)\b).*"
              r"(phone|mobile|t[eé]l[eé]phone|telefon|telefoon)"),
    ("linkedin", r"linkedin"),
    ("location", r"^(current )?(city|location)|where are you (based|located)|^ville$|^wohnort$"),
    ("located_in", r"^(are|do) you (currently )?(located|based|live|living|reside|residing) in\b"),
    ("sponsorship", r"sponsor|spon\w*ship|visa"),
    (
        "work_authorisation",
        r"(authori[sz]ed|eligib|right|permit)\w* to work|work (authori[sz]ation|permit)",
    ),
    ("relocation", r"relocat|umzug|d[eé]m[eé]nagement|mudanza|verhuiz"),
    ("driving_licence", r"driving licen[cs]e|driver'?s licen[cs]e|f[uü]hrerschein|permis de conduire"),
    ("nationality", r"^(what is )?(your )?(citizenship|nationality|country of citizenship)\b|"
                    r"staatsangeh|nationalit[eé]|nacionalidad|nationaliteit"),
    ("citizen", r"citi?zen|permanent residen"),
    ("clearance", r"(?!.*\bcode\b)(security clearance|\bclearance\b)"),
    (
        "previous",
        r"(ever|previously|before|in the past)\W.{0,60}(work|employ|interview)"
        r"|(worked|employed|interviewed)\W.{0,40}(before|previously|in the past)",
    ),
    ("office", r"in[- ]person|on[- ]?site|in (the|our|one of our) offices?|hybrid|days? (a|per) week"),
    ("acknowledge", r"(privacy|data protection|datenschutz|ai|artificial intelligence) (notice|policy|statement)|"
                    r"(processing|collection|use) of (my|your) (personal )?data|"
                    r"i have read (and understood )?(the )?(privacy|data protection|ai)"),
    ("notice", r"notice period|k[uü]ndigungsfrist|opzegtermijn|pr[eé]avis"),
    ("start_date", r"start date|earliest start|when can you start|available to start|availability|"
                    r"startdatum|date de d[eé]but|fecha de (inicio|incorporaci)|aanvangsdatum"),
    # what the candidate earns now: only they know it; never their expectation
    ("current_salary", r"\b(current|present|existing|last|previous|latest|most recent)\b.{0,25}"
                       r"\b(salary|compensation|pay|ctc|remuneration|base|package|earnings)\b|"
                       r"\b(salary|compensation|pay|ctc|package)\b.{0,20}\b(current(ly)?|now|today)\b|"
                       r"\bcurrently (earn|paid|making)\b|\bwhat do you (currently )?earn\b"),
    ("salary", r"salary|compensation|pay expectation|r[eé]mun[eé]ration|gehalt|salaris"),
    # criminal convictions: only from the candidate's own answer, never guessed
    ("convictions", r"\bconvict|criminal (record|offen[cs]e|history|background)|\bunspent\b"),
    (
        "total_years",
        r"^(how many )?(total )?years (of )?(professional |work |relevant )?experience|"
        r"jahre berufserfahrung|ann[eé]es d exp[eé]rience|a[nñ]os de experiencia|jaar werkervaring",
    ),
    ("source", r"how did you (hear|find)|where did you (hear|find|see)|referr(al|ed) source"),
    # the letter box, also when it says it is optional or how long it may be: a letter that
    # was written is always given, never left empty
    ("cover_letter", r"^(your |a |add a |write a )?(cover(ing)? letter|motivation(al)?( letter)?|"
                     r"letter of motivation|lettre de motivation|motivatiebrief|sollicitatiebrief)"
                     r"( optional| \w+ optional)?( (max(imum)?|up to|limit)\b.*)?$|anschreiben|"
                     # a note to the employer (SmartRecruiters: "Message to the Hiring Team")
                     r"^(a )?(message|note) (to|for) (the )?(hiring (team|manager)|recruiter|employer)|"
                     r"^let (the company|us|them) know about your interest"),
    ("privacy", r"(privacy|data protection|datenschutz|confidentialit\w*) (notice|policy|statement)|"
                r"(processing|collection|use) of (my|your) (personal )?data|"
                r"^(privacy notice|privacy policy|data protection notice)$"),
]


# A question that asks whether a person or a program is filling in the form. Visaly never
# answers it, either way: the candidate answers it themselves (it is about who is at the form).
AUTOMATION_QUESTION = re.compile(
    r"\bare you (an? )?(human|person|real person|bot|robot|ai)\b|\bhuman or (an? )?(bot|ai|machine|robot)\b|"
    r"\b(ai|ai agent|bot|automated|automation|chatbot)\b.{0,40}\b(fill|complet|submit|writ)\w*\b.{0,30}\b(application|form)\b",
    re.I)
AUTOMATION_ANSWER = re.compile(
    r"\bi am (an? )?(ai|bot|robot|automated|automation|language model|llm|ai agent|program)\b|"
    r"\bautomated (program|tool|agent|system|script|submission|applicant)\b|\bnot a (human|person)\b|"
    r"^\s*(yes,? )?i am (a )?(human( being)?|real person|person)\s*\.?\s*$", re.I)


# Never-touch fields (C1): passwords and one-time/verification codes are
# the candidate's alone. They are parked before bank, rules or AI, so an
# "Email verification code" box can never be filled with the email address
# (the email rule matches the word "email" in it), and a code is never
# asked of a model, banked or learned.
NEVER_TOUCH = re.compile(
    r"\b(password|passphrase|pass phrase|passcode|pass code|current password|"
    r"new password|confirm password|otp|one[- ]time (code|passcode|password|pin)|"
    r"verification code|security code|authentication code|auth code|"
    r"confirmation code|access code|login code|sign[- ]in code|"
    r"two[- ]factor|multi[- ]factor|\bmfa\b|\b2fa\b|authenticator( code)?|"
    r"recovery (code|key)|backup (code|key)|sms (code|verification)|"
    r"(email|e mail|text message|mobile) (verification )?(code|otp|pin)|"
    r"code (sent|emailed|texted|by sms|by email|to your)|"
    r"security (answer|question)|secret (answer|question)|"
    r"mother s maiden|maiden name|"
    r"captcha|recaptcha|hcaptcha|turnstile|robot check|enter the code|"
    r"verif\w* (code|pin)|email verification|phone verification|"
    r"passwort|kennwort|mot de passe|contrase\w*a|senha|wachtwoord|"
    r"codice di verifica|codigo de verificaci\w*|code de v\w*rification|"
    r"best\w*tigungscode|sicherheitscode|\bpin\b)\b", re.IGNORECASE)
NEVER_TOUCH_WHY = ("a password or verification code: only you can enter "
                   "this — Visaly never types, asks for or keeps codes")


def _spaced_words(value):
    """CamelCase / snake_case field names as words ("OTPCode" -> "OTP Code")."""
    text = re.sub(r"[_.\-]+", " ", str(value or ""))
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return " ".join(text.split())


def never_touch(label, field=None):
    """True for a password / OTP / verification-code field, by its label,
    its type, or what the page coded it as (autocomplete/name/id)."""
    field = field or {}
    if str(field.get("type") or "").lower() == "password":
        return True
    coded = " ".join(str(field.get(k) or "") for k in
                     ("auto", "autocomplete", "code", "name", "id"))
    if re.search(r"one-time-code|current-password|new-password|"
                 r"\b(password|passphrase|passwort|otp|mfa)\b|"
                 r"(verification|recovery|backup|sms|email|security)[-_ ]?(code|answer|question)",
                 coded, re.IGNORECASE):
        return True
    return bool(NEVER_TOUCH.search(_spaced_words(label)))


def automation_check(label, options=None, value=None):
    """True for a question that checks whether a person or a program fills in the form, or an
    answer that speaks about that. Visaly leaves these to the candidate."""
    if AUTOMATION_QUESTION.search(str(label or "")):
        return True
    return any(AUTOMATION_ANSWER.search(str(o or "")) for o in [*(options or []), value])


# Hard declarations (round-2 C3): a tick or "yes" that legally binds the
# candidate is theirs alone, whatever the privacy-notice setting says. This
# classifier runs before the bank, rules and the model. The one narrow
# exception is merely acknowledging a privacy/AI notice itself, with no
# terms, background check, talent pool, marketing or wider consent bundled
# in; talent-pool retention is its own opt-in, never the privacy setting.
_TALENT_POOL = re.compile(
    r"talent (pool|community|network)|future (opportunities|roles|vacancies|"
    r"positions|openings)|keep (my|your|me) (details|data|information|"
    r"application|cv|resume|profile)|retain (my|your) (details|data|"
    r"information|application|cv|resume|profile)|store (my|your) (details|"
    r"data|information|application)|job alerts?|marketing (emails?|messages?|"
    r"communications?)|newsletter", re.IGNORECASE)
_PRIVACY_NOTICE = re.compile(
    r"(privacy|data protection|datenschutz|confidentialit\w*|ai|artificial "
    r"intelligence)([- ]use)? (notice|policy|statement)|"
    r"(processing|collection|use) of (my|your) (personal )?data", re.IGNORECASE)
_DECLARATION_EXTRA = re.compile(
    r"terms( and conditions| of (use|service|employment))?|conditions of|"
    r"background (check|screening|investigation)|drug (test|screening)|"
    r"reference (check|checks)|truth|true and (complete|"
    r"accurate)|accurate and complete|information (provided|given|in this) "
    r"(is|are) (true|correct|accurate)|declaration|declare|certify|"
    r"authori[sz]ation to|"
    r"share (my|your) (data|details|information)|third part", re.IGNORECASE)
_DECLARATION_SAY = re.compile(
    r"\bi (confirm|declare|agree|consent|certify|acknowledge|understand|"
    r"authori[sz]e|accept)\b|\bby (submitting|applying|ticking|checking)\b|"
    r"\b(confirm|declare|certify) that\b|legal(ly)? (agree|confirm|declare)|"
    r"\bdeclaration\b|\bsignature\b|\bsign (below|here)\b", re.IGNORECASE)


def declaration_kind(label, field=None):
    """'declaration', 'talent_pool', 'privacy_notice' or None for a label.

    A bundled label ("I have read the privacy notice and agree to the terms
    and a background check") is a declaration, never a privacy notice: the
    extra consent wins over the narrow exception, however it is worded."""
    text = " ".join(str(label or "").split())
    if not text:
        return None
    section = str((field or {}).get("section") or "")
    if _TALENT_POOL.search(text):
        return "talent_pool"
    if _PRIVACY_NOTICE.search(text) and not _DECLARATION_EXTRA.search(text) \
            and not _TALENT_POOL.search(section):
        # "I agree to the privacy notice" / "I confirm I have read the
        # privacy notice": acknowledgement of the notice alone.
        return "privacy_notice"
    if _DECLARATION_SAY.search(text) or _DECLARATION_EXTRA.search(text):
        # A plain factual question is not a declaration merely for naming a
        # topic ("Are you willing to undergo a background check?" is a
        # standing answer; "I consent to a background check" is not).
        if re.match(r"\s*(are|do|does|did|have|has|will|would|can)\s+you\b",
                    text, re.IGNORECASE) and not _DECLARATION_SAY.search(text):
            return None
        return "declaration"
    return None


DECLARATION_WHY = ("a declaration or consent only you can give: Visaly never "
                   "ticks or agrees to it for you")
TALENT_POOL_WHY = ("keeping your details for future roles is your own "
                   "opt-in: Visaly never agrees to it under the privacy setting")


# Questions about someone else (a referee, an emergency contact, a manager to contact): the
# candidate's own name, email, phone or address never goes there.
ANOTHER_PERSON_WHY = "about another person: only you can give their details"
CONTACT_WORDS = re.compile(
    r"\b(name|first name|last name|surname|full name|e ?mail|phone|mobile|telephone|tel|"
    r"address|street|city|town|post ?code|zip( code)?|linkedin)\b")
OTHER_IN_LABEL = re.compile(
    r"\breferee|\breference s?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)|"
    r"\bemergency\b|\bnext of kin\b|\bguardian|\bspouse\b|\bpartner\b|\bwife\b|\bhusband\b|"
    r"\b(mother|father|parent|family member)( s)?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)|"
    r"\breferr(er|ing|ed you)\b|"
    r"\b(manager|supervisor)( s)?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)")
OTHER_IN_SECTION = re.compile(
    r"\breferee|^references?\b|\b(professional|personal|character|employment|work) references?\b|"
    r"\breference (\d|one|two|three|details|contact|information)\b|\bemergency contact|"
    r"\bnext of kin\b|\b(manager|supervisor)( s)? (details|contact|information)\b|"
    r"\bcontact (details )?(of|for) (your )?(manager|supervisor|referee)")


def another_person(label, section=None):
    """True for a contact-details question about someone other than the candidate: by its own
    words ("Referee email") or the part of the form it sits in ("Email" under "References")."""
    key = input_key(label or "")
    if not CONTACT_WORDS.search(key):
        return False
    return bool(OTHER_IN_LABEL.search(key) or OTHER_IN_SECTION.search(input_key(section or "")))


# A yes/no question asked in the negative ("Are you NOT authorised", "Do you not require
# sponsorship", "Are you unable to"): the plain question's answer would say the opposite.
NEGATED = re.compile(
    r"\b(are|do|does|did|is|will|would|have|has|can|could|should)\s+you\s+not\b|"
    r"\b(aren t|don t|doesn t|didn t|won t|wouldn t|haven t|hasn t|can t|cannot|isn t)\b|"
    r"\bunable\b|\bineligible\b|"
    r"\bnot (able|authori[sz]ed|eligible|permitted|allowed|entitled|legally)\b")
UNSAY = [(r"\b(are|do|does|did|is|will|would|have|has|can|could|should)\s+you\s+not\b", r"\1 you"),
         (r"\baren t\b", "are"), (r"\bdon t\b", "do"), (r"\bdoesn t\b", "does"),
         (r"\bdidn t\b", "did"),
         (r"\bwon t\b", "will"), (r"\bwouldn t\b", "would"), (r"\bhaven t\b", "have"),
         (r"\bhasn t\b", "has"), (r"\bcan t\b|\bcannot\b", "can"), (r"\bisn t\b", "is"),
         (r"\bunable\b", "able"), (r"\bineligible\b", "eligible"), (r"\bnot (?=\w)", "")]
# two asks in one question: "... the UK and do you require sponsorship?"
COMPOUND = re.compile(
    r"\b(and|or|also)\s+(?=(do|does|are|is|will|would|have|has|can|could|did)\s+you\b)")
CLOSED = re.compile(r"^\W*(do|does|did|are|is|will|would|have|has|can|could|should)\b")
TWO_ASKS_WHY = "two questions in one: only you can answer both"
NEGATIVE_WHY = "asked in the negative (\"not\"): only you should answer it"


def _truth(value, options):
    """Whether a rule's answer says yes (True) or no (False); None when it says neither."""
    if value is None:
        return None
    if options:
        yes, no = yes_no(options, True), yes_no(options, False)
        if yes != no and value in (yes, no):
            return value == yes
        return None
    said = input_key(str(value))
    if re.match(r"(yes|true|checked)\b", said):
        return True
    if re.match(r"no\b", said):
        return False
    return None


def _yes_no_shaped(field):
    """A question answered yes or no: two such choices, or a closed question ("Are you...")."""
    options = field.get("options") or []
    if options:
        yes, no = yes_no(options, True), yes_no(options, False)
        return bool(yes and no and yes != no)
    return bool(CLOSED.search(input_key(field.get("label") or "")))


def guard(field, facts):
    """A negated or two-part yes/no question that a rule would answer: ("answer", value) with
    the rule's answer turned the right way round, or ("park", why). None when neither applies."""
    label = str(field.get("label") or "")
    key = input_key(label)
    if not _yes_no_shaped(field):
        return None
    options = field.get("options") or []
    two = COMPOUND.search(key)
    parts = [key[:two.start()], key[two.end():]] if two else \
        [part for part in label.split("?") if CLOSED.search(input_key(part))]
    if len(parts) >= 2:
        said = set()
        for part in parts:
            one = {**field, "label": input_key(part)}
            category = rule_category(one["label"])
            said.add(_truth_as_asked(one, category, facts) if category else None)
        if len(said) == 1 and None not in said:
            value = yes_no(options, said.pop()) if options else None
            return ("answer", value) if value else ("park", TWO_ASKS_WHY)
        return ("park", TWO_ASKS_WHY)
    if NEGATED.search(key):
        category = rule_category(key)
        truth = _truth_as_asked(field, category, facts) if category else None
        if truth is not None and options:
            return ("answer", yes_no(options, truth))
        return ("park", NEGATIVE_WHY)
    return None


def _truth_as_asked(field, category, facts):
    """The yes or no to the question as asked: a rule answers it asked plainly (its "not"
    taken out), and that answer is turned round."""
    key = input_key(field.get("label") or "")
    negated = bool(NEGATED.search(key))
    if negated:
        for pattern, plain in UNSAY:
            key = re.sub(pattern, plain, key)
        key = " ".join(key.split())
        category = rule_category(key) or category
    said = rule_answer(category, {**field, "label": key}, facts)
    truth = _truth(said, field.get("options") or [])
    return None if truth is None else (not truth if negated else truth)


def sensitive_category(key):
    for category, pattern in SENSITIVE.items():
        if re.search(pattern, key):
            return category
    return None


def misplaced(label, value, answers):
    """The phone number given for a question that is not the phone number (an extension, the
    kind of phone, a country code), or the salary the candidate is looking for given for what
    they earn now, or any answer about who fills in the form (a person or a program): written
    by an earlier, looser rule. Not used again."""
    if automation_check(label, value=value) or never_touch(label):
        return True
    if re.fullmatch(r"\+?\s*\d{1,4}", str(value).strip()) and \
            re.search(r"\bcountry\b|\bnationality\b|\bcitizenship\b", input_key(label)) and \
            not re.search(r"\b(code|dial|calling|prefix|phone)\b", input_key(label)):
        return True  # a dialling code ("+92") saved for the country: from a phone box's menu
    code = re.search(r"\+\s?(\d{1,4})\b", str(value))
    if code and re.search(r"\bcountry\b", input_key(label)):
        own = {m.group(1) for v in answers.values()
               for m in [re.match(r"\s*\+\s?(\d{1,4})[\s-]", str(v))] if m}
        if own and code.group(1) not in own:
            return True  # "Guyana +592" chosen for a candidate whose number starts +92
    if rule_category(input_key(label)) == "current_salary":
        return bool(re.search(r"\b(looking for|expect|open to discussing)", str(value), re.I))
    if rule_category(input_key(label)) == "phone":
        return False
    numbers = {re.sub(r"\D", "", str(v)) for k, v in answers.items()
               if rule_category(input_key(k)) == "phone"}
    digits = re.sub(r"\D", "", str(value))
    about_phone = re.search(r"phone|mobile", input_key(label))  # its extension, kind or code
    return len(digits) >= 7 and (digits in numbers or bool(about_phone))


# Classify traps (M5): wordings a plain rule would misread. Years with a
# named skill is not total years; the job's city is not the candidate's
# city; a previous employer/salary is not the current one. Returning no
# category leaves these to the AI / the candidate, never to a wrong rule.
CLASSIFY_TRAP = re.compile(
    r"\b(previous|former|prior|last) (employer|company|job title|role)\b|"
    r"\b(job|role|position|office) (city|location)\b|"
    r"\bcity (of|for) (the )?(job|role|position)\b|"
    r"\bwhere is (the )?(job|role|position) (based|located)\b")



def classify_trap(label):
    key = input_key(_spaced_words(label))
    if CLASSIFY_TRAP.search(key):
        return True
    # "years of experience with Python" / "in Java": a named skill, unless
    # the question plainly asks for the total
    if "total" not in key and re.search(
            r"\byears?\b[^?]{0,60}\b(with|using)\s+[a-z]", key):
        return True
    if "total" not in key and re.search(
            r"\byears? of (professional |work |relevant )?experience in\s+"
            r"(?!(total|all|your career|the field)\b)[a-z]", key):
        return True
    return False


def rule_category(key):
    if never_touch(key) or classify_trap(key):
        return None
    if declaration_kind(key) == "declaration":
        # a typed signature/initials is the one declaration with its own
        # explicit leave (sign_declarations, checked in rule_answer)
        for category, pattern in RULES:
            if category == "declaration" and re.search(pattern, key):
                return category
        return None  # hard declarations are parked before rules (resolve)
    if re.search(r"\bcode\b", key) and not re.search(
            r"\b(country|calling|dial|dialling|phone|postal|zip|area) code\b", key):
        return None  # "email code" / "clearance code" is a code, not a contact/clearance
    for category, pattern in RULES:
        if re.search(pattern, key):
            return category
    return questions.category(key)  # the wider catalogue: essays, profile facts, standing answers


_LONG_CONSEQUENTIAL = re.compile(
    r"\b(agree|consent|confirm|declare|certify|acknowledge|accept|terms|"
    r"sponsor\w*|visa|authori\w*|eligible|right to work|convict\w*|criminal)\b")


def _bare_yes_no(target):
    return target in ("yes", "no", "y", "n", "true", "false",
                      "oui", "non", "ja", "nein", "nee", "si")


def pick_option(options, wanted):
    """Return the option matching `wanted` (exact, then prefix), else None.

    Exact duplicate options park (None): two identical choices are two
    different controls, and picking the first is a guess. A bare Yes/No
    never picks a long consent/sponsorship/authorisation option: "Yes"
    from another question must not become "Yes, I agree…" or "Yes, I
    will require sponsorship". Containment must be at a word boundary
    and at the start (after any leading dial-code digits): "London"
    never picks "Londonderry", and "York" never picks "New York" —
    a different place is not a match. An empty/punctuation-only option
    or wanted value matches nothing."""
    if not options:
        return wanted
    pairs = []
    for option in options:
        if option is None:
            continue
        text = option if isinstance(option, str) else str(option)
        key = input_key(text)
        if key:  # an empty key is inside every string; it matches nothing
            pairs.append((key, text))
    target = input_key(wanted if isinstance(wanted, str) else str(wanted or ""))
    if not target:
        return None
    exact = [option for key, option in pairs if key == target]
    if len(exact) > 1:
        return None
    if exact:
        return exact[0]
    folded = {}
    for key, option in pairs:
        folded.setdefault(key, option)
    target_words = target.split()
    hits = []
    for key, option in folded.items():
        if _bare_yes_no(target) and len(key.split()) > 3 \
                and _LONG_CONSEQUENTIAL.search(key):
            continue
        if target.isdigit():  # "92" is not inside "guyana 592"; short
            # words ("York") still use the prefix rule below
            if re.search(rf"(^| ){re.escape(target)}( |$)", key):
                hits.append(option)
            continue
        words = key.split()
        # Prefix containment either way ("London" / "London, United
        # Kingdom"), allowing leading digit tokens ("92 Pakistan").
        stripped = words[1:] if words and words[0].isdigit() else words
        if stripped[:len(target_words)] == target_words \
                or target_words[:len(words)] == words:
            hits.append(option)
    return hits[0] if len(hits) == 1 else None
def yes_no(options, value):
    word = "yes" if value else "no"
    if not options:
        return word.capitalize()
    plain = [option for option in options
             if input_key(option) == word or input_key(option) in (
                 {"oui", "ja", "si"} if value else {"non", "nein", "nee"})]
    if len(plain) > 1:
        return None  # exact duplicates: which control is a guess
    if plain:
        return plain[0]
    for option in options:
        key = input_key(option)
        # a short "Yes, I do" is a yes; a long consent/sponsorship
        # sentence starting with Yes is a declaration, never a bare yes
        if key.startswith(word + " ") and len(key.split()) <= 4 \
                and not _LONG_CONSEQUENTIAL.search(key):
            return option
    if not value:  # options that say it in words: "I do not have a licence"
        for option in options:
            key = input_key(option)
            if re.search(r"\b(do not|don t|dont|does not|i have no|i hold no|none)\b", key) \
                    and "yes" not in key.split():
                return option
    return None


def total_years(profile, today=None):
    today = today or date.today()
    months = set()
    evidence = profile.get("evidence") if isinstance(profile, dict) else None
    items = evidence.values() if isinstance(evidence, dict) else \
        evidence if isinstance(evidence, list) else []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "role":
            continue
        parsed = []
        for raw in (item.get("start"),
                    item.get("end") or f"{today.year:04d}-{today.month:02d}"):
            match = re.fullmatch(r"(\d{4})-(\d{1,2})", str(raw or "").strip())
            if not match or not 1 <= int(match.group(2)) <= 12 \
                    or not 1900 <= int(match.group(1)) <= today.year + 1:
                parsed = None
                break
            parsed.append(int(match.group(1)) * 12 + int(match.group(2)))
        if parsed is None or parsed[1] < parsed[0]:
            continue  # an invalid month/date is skipped, never counted
        months.update(range(parsed[0], parsed[1] + 1))
    return len(months) // 12

class Facts:
    """Everything rules may draw on, loaded once per application."""

    def __init__(self, folder: Path, profile: dict, job: dict, letter_text: str = ""):
        # Corrupt or hand-mangled JSON on disk reads as "nothing saved",
        # never a crash that stops every application.
        def load_dict(path):
            try:
                data = json.loads(path.read_text("utf-8")) if path.is_file() else {}
            except (OSError, ValueError):
                return {}
            return data if isinstance(data, dict) else {}

        self.folder = Path(folder)
        self.profile = profile if isinstance(profile, dict) else {}
        self.job = job if isinstance(job, dict) else {}
        self.letter_text = letter_text if isinstance(letter_text, str) else ""
        self.onboarding = load_dict(
            self.folder / "onboarding" / "sources" / "onboarding-answers.json")
        self.standing = load_dict(self.folder / "answers.json")
        self.settings = load_dict(self.folder / "policy.json")
        try:
            self.inferred = infer.usable(self.folder)
        except Exception:
            self.inferred = {}

    def get(self, key, default=None):
        """Later answers (answers.json, edited in the dashboard) win over onboarding."""
        first, later = self.onboarding.get(key, default), self.standing.get(key)
        if isinstance(first, dict) and isinstance(later, dict):
            return {**first, **later}  # one country's answer does not erase the default
        return first if later is None else later

    def contact(self, pattern):
        for value in self.profile.get("contact", []):
            if re.search(pattern, value, re.IGNORECASE):
                return value
        return None


def fold_words(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).split())


# words a form uses for a country's citizens, to tell whose citizenship a question is about
CITIZEN_WORDS = {
    "CA": ("canadian", "canada"), "GB": ("british", "uk", "united kingdom", "britain"),
    "US": ("american", "us", "u s", "usa", "united states"), "IE": ("irish", "ireland"),
    "NL": ("dutch", "netherlands"), "FR": ("french", "france"), "IT": ("italian", "italy"),
    "DE": ("german", "germany"), "AU": ("australian", "australia"),
    "SE": ("swedish", "sweden"), "NO": ("norwegian", "norway"), "DK": ("danish", "denmark"),
    "PT": ("portuguese", "portugal"), "LU": ("luxembourgish", "luxembourg"),
    "AE": ("emirati", "uae", "united arab emirates"), "SA": ("saudi", "saudi arabia"),
    "QA": ("qatari", "qatar"), "KW": ("kuwaiti", "kuwait"), "OM": ("omani", "oman"),
    "BH": ("bahraini", "bahrain"),
    "EU": ("eu", "eea", "european"),
}


def citizen_answer(field, facts, country):
    """"Are you a Canadian citizen or permanent resident?" and "This role requires Canadian
    citizenship": answered from the candidate's nationality, never guessed in their favour."""
    nationality = facts.get("nationality") or (
        getattr(facts, "inferred", {}).get("nationality") or {}).get("value")
    if not nationality:
        return None
    label = f" {fold_words(field.get('label', ''))} "
    asked = [code for code, words in CITIZEN_WORDS.items()
             if any(f" {word} " in label for word in words)] or [country]
    mine = fold_words(nationality)
    holds = any(mine in CITIZEN_WORDS.get(code, ()) for code in asked)
    if not holds and "permanent residen" in label:
        needs = facts.get("needs_sponsorship", {})
        if isinstance(needs, dict):
            needs = needs.get(country, needs.get("default"))
        holds = needs is False
    options = field.get("options") or []
    if options:
        return yes_no(options, holds)
    if field.get("type") == "checkbox":
        return "yes" if holds else None
    return "Yes." if holds else f"No. I hold {nationality} citizenship."


COUNTRY_NAMES = {"GB": "the UK", "IE": "Ireland", "CA": "Canada", "NL": "the Netherlands",
                 "FR": "France", "IT": "Italy", "DE": "Germany", "CH": "Switzerland",
                 "US": "the United States", "AU": "Australia", "FI": "Finland",
                 "SE": "Sweden", "NO": "Norway", "DK": "Denmark", "LU": "Luxembourg",
                 "PT": "Portugal", "AE": "the United Arab Emirates", "SA": "Saudi Arabia",
                 "QA": "Qatar", "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain"}
# "Do you have the right to work in the UK without sponsorship?": Yes means no visa is needed
HOLDS_RIGHT = re.compile(
    r"\b(authori[sz]ed|eligib\w*|entitled|right|permi\w+|able|allowed|legally)\b.{0,40}\bwork|"
    r"work (authori[sz]ation|permit|status|eligibility)|right to work|\bwithout\b.{0,40}sponsor|"
    r"\b(do|does) not (need|require)\b.{0,30}sponsor", re.IGNORECASE)
ASKS_NEED = re.compile(
    r"\b(require|need|requiring|needing)\b.{0,60}(sponsor|visa|permit)|sponsor\w*.{0,30}"
    r"(required|needed|necessary)", re.IGNORECASE)
OPTION_NEEDS = re.compile(
    r"require|need|sponsor(ship)? (is )?(required|needed)|no right|not (authori[sz]ed|eligible|"
    r"permitted)|do not (have|hold)|don't (have|hold)|will need|visa required|no permit", re.I)
OPTION_FREE = re.compile(
    r"citizen|permanent residen|settled|indefinite|no sponsor|not (need|require)|without "
    r"sponsor|unrestricted|already (have|hold)|i (have|hold) (the|a) (right|permit|visa)", re.I)
NUMBER_ONLY = re.compile(r"\b(numbers? only|digits only|numeric|no (symbols|commas|currency))\b",
                         re.IGNORECASE)
SYMBOLS = {"GBP": "£", "EUR": "€", "CAD": "CA$", "CHF": "CHF ", "USD": "$"}


def salary_sentence(amount, currency):
    """The candidate's floor as a range in a sentence, never a bare figure: the floor up to
    about 15% above it, rounded to whole thousands. Longest wording first, for short boxes."""
    low = int(-(-float(amount) // 1000) * 1000)  # up to the next thousand
    high = int(round(low * 1.15 / 1000) * 1000)
    sign = SYMBOLS.get(currency, f"{currency} ")
    span = f"{sign}{low:,} to {sign}{high:,} a year"
    return (f"I am looking for {span} gross, and I am open to discussing this in light of "
            "the full package.", f"I am looking for {span}.", span)


def permit_answer(field, needs, facts, country):
    """Work-permit and sponsorship questions, answered from whether the candidate needs
    sponsorship there. Read by what the question asks, not by one word in it: 'Do you have the
    right to work without sponsorship?' is No for someone who needs a visa; 'Will you need
    sponsorship?' is Yes. A written question gets a sentence, never a bare Yes or No."""
    label = str(field.get("label", ""))
    options = field.get("options") or []
    holds = bool(HOLDS_RIGHT.search(label))
    asks_need = bool(ASKS_NEED.search(label)) and not re.search(
        r"\bwithout\b.{0,40}(sponsor|visa)|not (need|require)", label, re.IGNORECASE)
    yes = needs if asks_need and not holds else (not needs if holds else needs)
    if asks_need and holds:  # "eligible to work ... or will you require sponsorship?"
        yes = None
    place = COUNTRY_NAMES.get(country, "this country")
    support = facts.get("sponsorship_support")
    if needs:
        sentence = (f"I do not currently hold a work permit or visa for {place}, so I will need "
                    "visa sponsorship to take up this role.")
        if support:
            sentence += " " + support
    else:
        sentence = f"I am authorised to work in {place} and do not need visa sponsorship."
    if options:
        plain = [o for o in options if input_key(o) in (
            "yes", "no", "oui", "non", "ja", "nein", "nee", "si")]
        if len(plain) >= 2 and yes is not None:
            return yes_no(options, yes)
        wanted, other = (OPTION_NEEDS, OPTION_FREE) if needs else (OPTION_FREE, OPTION_NEEDS)
        found = [o for o in options if wanted.search(o) and not (needs and re.search(
            r"(do|does|will) not (need|require)|no sponsor|without sponsor", o, re.I))]
        if len(found) == 1:
            return found[0]
        if not found:
            rest = [o for o in options if not other.search(o) and re.search(r"other|none", o, re.I)]
            return rest[0] if len(rest) == 1 else None
        return None  # several could be right: the candidate picks
    if field.get("type") in ("text", "textarea", None, ""):
        closed = re.match(r"\W*(do|does|did|are|is|will|would|have|has|can|could)\b", label, re.I)
        return f"{'Yes' if yes else 'No'}. {sentence}" if closed and yes is not None else sentence
    return None if yes is None else yes_no(options, yes)


def _own(facts, category):
    """The candidate's own saved answer to a question of this category, if any."""
    folder = getattr(facts, "folder", None)
    if not folder:
        return None
    for key, entry in load_bank(folder).items():
        if entry.get("source") == "candidate" and entry.get("value") and rule_category(key) == category:
            return entry["value"]
    return None


def convictions_answer(field, facts):
    """'No' only when the candidate said they have no convictions; never guessed."""
    own = _own(facts, "convictions")
    if not own or not re.match(r"\s*(no\b|none|i (do not|don t|dont) have|i have no|not)", input_key(own)):
        return None
    options = field.get("options") or []
    label = input_key(field.get("label") or "")
    if field.get("type") == "checkbox" or re.search(r"\b(i confirm|i declare)\b", label):
        return "yes" if re.search(r"\b(no|not|none|do not|don t|without)\b", label) else None
    if not options and re.search(r"details|please (give|provide|explain|describe)|if (yes|applicable|so)", label):
        return "Not applicable"
    return yes_no(options, False)


def rule_answer(category, field, facts):
    options = field.get("options") or []
    if category == "convictions":
        return convictions_answer(field, facts)
    name = facts.profile.get("name", "")
    country = facts.job.get("country", "").upper()
    if category == "declaration":
        if not facts.get("sign_declarations") or not name or options:
            return None  # their own signature: typed only when they allowed it in Profile
        label = input_key(field.get("label", ""))
        return "".join(part[0].upper() for part in name.split()) if "initial" in label else name
    if category == "website":
        site = facts.get("website") or next((v for v in facts.profile.get("contact", [])
                                              if re.search(r"https?://|www\.|\.\w{2,}/", v)
                                              and not re.search(r"linkedin|@", v, re.I)), None)
        return site or None
    if category == "first_name":
        return name.split()[0] if name else None
    if category == "last_name":
        return " ".join(name.split()[1:]) or None
    if category == "full_name":
        return name or None
    if category == "email":
        return facts.get("email") or facts.contact(r"@")
    if category == "phone":
        number = facts.get("phone") or facts.contact(r"^\+?[\d ()-]{7,}$")
        return values.format_phone(number, country=country) if number else None
    if category == "phone_country":  # from the candidate's own number: "+92 303..." -> "+92"
        number = str(facts.get("phone") or facts.contact(r"^\+?[\d ()-]{7,}$") or "")
        dial = values.dial_code(number, country=country)
        if not dial:
            return None
        if not options:
            return "+" + dial
        for digits in (dial,):
            hit = [o for o in options if re.search(rf"\+\s*{digits}(?!\d)|\(0*{digits}\)|^0*{digits}$", o)]
            if len(hit) == 1 or (hit and len({re.sub(r"\W", "", h) for h in hit}) == 1):
                return hit[0]
            if hit:  # several countries share the code (+1): the one the candidate lives in
                place = str(facts.get("city") or facts.get("country") or "").casefold()
                return next((h for h in hit if any(w and w in h.casefold() for w in
                                                   re.split(r"[ ,]+", place) if len(w) > 3)), None)
        return None
    if category == "linkedin":
        value = facts.get("linkedin") or facts.contact(r"linkedin")
        return f"https://{value}" if value and not value.startswith("http") else value
    if category == "location":
        city = facts.profile.get("city") or facts.get("city", "")
        return pick_option(options, city) or values.country_option(options, city)
    if category == "driving_licence":
        item = getattr(facts, "inferred", {}).get(f"driving_licence.{country}")
        if item is None:
            return None  # licences do not carry across countries: ask, never guess
        return yes_no(options, bool(item["value"])) if options else (
            "Yes" if item["value"] else "No")
    if category == "nationality":
        value = facts.get("nationality") or (
            getattr(facts, "inferred", {}).get("nationality") or {}).get("value")
        return ((pick_option(options, value) or values.country_option(options, value))
                if options else value) if value else None
    if category == "located_in":
        # "Are you located in Ottawa and able to work on site?": answered from the city on the
        # CV. Someone elsewhere who will relocate says so when the form allows text.
        city = str(facts.profile.get("city") or facts.get("city") or "")
        label = str(field.get("label", ""))
        here = bool(city) and fold_words(city.split(",")[0]) in fold_words(label)
        if here:
            return yes_no(options, True) if options else f"Yes, I am based in {city}."
        if not city:
            return None
        if options:
            moving = [o for o in options if re.search(r"relocat|willing to move", o, re.I)]
            return moving[0] if len(moving) == 1 and facts.get("willing_to_relocate") else yes_no(options, False)
        if facts.get("willing_to_relocate"):
            return f"Not yet: I am based in {city} and willing to relocate for this role."
        return f"No, I am based in {city}."
    if category in ("sponsorship", "work_authorisation") and re.search(
            r"(country|where) (that )?you (currently )?(reside|live|are based)|your (current )?"
            r"country of residence|where you (currently )?live", str(field.get("label", "")).casefold()):
        # about the candidate's own country, not the job's: a citizen there needs no visa
        return yes_no(options, category == "work_authorisation")
    if category in ("sponsorship", "work_authorisation"):
        needs = facts.get("needs_sponsorship", {})
        if isinstance(needs, dict):
            needs = needs.get(country, needs.get("default"))
        if needs is None:
            needs = infer.needs_sponsorship(facts.folder, country)
        if needs is None:
            return None
        return permit_answer(field, bool(needs), facts, country)
    if category == "relocation":
        # applying abroad is itself the wish to relocate: Yes unless the candidate said No
        willing = facts.get("willing_to_relocate")
        return yes_no(options, True if willing is None else bool(willing))
    if category in ("office", "previous"):
        value = facts.get({"office": "office_ok", "previous": "worked_before"}[category])
        if value is None and category == "office":
            value = True  # the job's own working pattern, accepted by applying
        return None if value is None else yes_no(options, bool(value))
    if category == "citizen":
        return citizen_answer(field, facts, country)
    if category == "clearance":
        # a clearance is something its holder knows about and lists; none on file means none
        value = facts.get("security_clearance") or "None"
        none = input_key(str(value)) in ("none", "no", "n a", "na")
        return yes_no(options, not none) if options else str(value)
    if category == "acknowledge":
        if declaration_kind(field.get("label") or "") != "privacy_notice":
            return None  # only the narrow notice acknowledgement, nothing bundled
        if not (facts.settings.get("accept_privacy_notices") or facts.get("accept_privacy_notices")):
            return None
        if field.get("type") == "checkbox":
            return "yes"
        agree = [o for o in options if re.search(r"\b(yes|agree|acknowledge|read|confirm|understand)", o, re.I)]
        return agree[0] if len(agree) == 1 else (yes_no(options, True) if options else None)
    if category == "notice":
        return (
            pick_option(options, facts.get("notice_period", ""))
            if facts.get("notice_period")
            else None
        )
    if category == "start_date":
        start = facts.get("earliest_start")
        return (values.format_date(start, label=field.get("label", ""),
                                   field_type=field.get("type")) if start else None)
    if category == "current_salary":
        current = facts.get("current_salary")
        return str(current) if current not in (None, "", {}) and not isinstance(current, dict) else None
    if category == "salary":
        floor = facts.get("salary_floor") or {}
        currency = {"GB": "GBP", "IE": "EUR", "CA": "CAD", "CH": "CHF", "US": "USD"}.get(country, "EUR")
        amount = floor.get(currency) if isinstance(floor, dict) else None
        if amount is None or field.get("type") in ("select", "combobox", "radio"):
            return None
        if field.get("type") == "number" or NUMBER_ONLY.search(str(field.get("label", ""))):
            return values.format_salary(amount, number_only=True)
        for text in salary_sentence(amount, currency):
            if len(text) <= (field.get("maxlength") or 10_000):
                return text
        return str(amount)
    if category == "total_years":
        years = total_years(facts.profile)
        return pick_option(options, str(years)) if options else str(years)
    if category == "source":
        if not options:
            return "Company careers page"
        # the job was found on the employer's own careers board
        for pattern in (r"company|careers?|website|job ?board|job ?site", r"^other\b|other$"):
            found = [o for o in options if re.search(pattern, o, re.I)
                     and not re.search(r"referr|employee|recruiter|event|meetup|agency", o, re.I)]
            if found:
                return found[0]
        return None
    if category == "cover_letter":
        return facts.letter_text or None
    if category == "privacy":
        if declaration_kind(field.get("label") or "") != "privacy_notice":
            return None
        if field.get("type") == "checkbox" and \
                (facts.settings.get("accept_privacy_notices")
                 or facts.get("accept_privacy_notices")):
            return "yes"
        return None
    return questions.answer(category, field, facts)


# the same answer in a form's other words ("Male" on one form, "Man" on another)
SAME_AS = {"male": ["man", "male"], "man": ["male", "man"], "female": ["woman", "female"],
           "woman": ["female", "woman"]}


def sensitive_answer(category, field, facts):
    options = field.get("options") or []
    standing = (facts.get("sensitive_answers") or {}).get(category)
    if not standing:
        item = getattr(facts, "inferred", {}).get(category)
        standing = item["value"] if item else None
    if standing:
        chosen = pick_option(options, standing)
        for other in SAME_AS.get(input_key(standing), []) if not chosen else []:
            chosen = next((o for o in options if input_key(o) in (other, f"{other}s")
                           or input_key(o).startswith(f"{other} ")), None)
            if chosen:
                break
        if chosen:
            return chosen
    for option in options:
        if PREFER_NOT.search(option):
            return option
    if not options and field.get("type") in ("text", "textarea") and not field.get("required"):
        return None
    return None


# Words that do not change what a question asks ("Are you fluent in Dutch?" and "Do you speak
# Dutch fluently?"); every other word must be the same for a saved answer to be reused.
FILLER = {"a", "an", "the", "do", "does", "you", "your", "are", "is", "be", "in", "at", "of",
          "to", "for", "please", "currently", "speak", "spoken", "language", "can", "would",
          "will", "have", "has", "with", "and", "or", "this", "role", "position", "job", "we",
          "us", "any", "there", "i", "me", "my", "if", "so", "indicate", "state", "tell",
          "select", "choose", "provide", "enter", "level", "what", "which"}


def _stem(word):
    for end in ("ly", "ing", "ed", "es", "s"):
        if len(word) > len(end) + 3 and word.endswith(end):
            return word[: -len(end)]
    return word


_NEGATION_WORDS = {"not", "never", "unable", "ineligible", "without",
                   "cannot", "cant", "dont", "doesnt", "didnt", "wont",
                   "wouldnt", "havent", "hasnt", "isnt", "arent"}


def negated(text):
    """Whether a question is asked in the negative. A banked answer to the
    plain question must never answer its negated twin (H1)."""
    words = input_key(str(text or "")).split()
    return bool(_NEGATION_WORDS & set(words)) or bool(NEGATED.search(
        input_key(str(text or ""))))


def meaning(key):
    """The words of a question that carry its meaning, lightly stemmed."""
    return frozenset(_stem(word) for word in key.split() if word not in FILLER)


def same_meaning(bank, key, options=None):
    """A saved answer to the same question asked in other words, or None. Only when the
    meaningful words are the same (so Dutch never answers German, and "not" is kept), and
    the saved answer is one of this form's choices."""
    return same_meaning_entry(bank, key, options)[0]


def same_meaning_entry(bank, key, options=None):
    """same_meaning's answer and the bank entry it came from: (None, {}) when there is none."""
    wanted = meaning(key)
    if len(wanted) < 2 or never_touch(key):
        return None, {}
    for saved, entry in bank.items():
        if never_touch(saved) or negated(saved) != negated(key):
            continue
        if saved != key and meaning(saved) == wanted and entry.get("value"):
            value = pick_option(options, entry["value"]) if options else entry["value"]
            if value:
                return value, entry
    return None, {}


def load_bank(folder):
    folder = Path(folder)
    path = folder / BANK_FILE
    try:
        bank = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        return {}  # corrupt bank: nothing reusable, never a crash
    if not isinstance(bank, dict):
        return {}
    bank = {key: entry for key, entry in bank.items()
            if isinstance(key, str) and isinstance(entry, dict)
            and isinstance(entry.get("value"), (str, int, float, bool))}
    wrong = [key for key, entry in bank.items()
             if automation_check(key, entry.get("options"), entry.get("value"))
             or never_touch(key)
             or misplaced(key, entry.get("value") or "", {})]
    if wrong:  # an answer about who fills in the form is never kept or used again
        for key in wrong:
            bank.pop(key)
        save_bank(folder, bank)
    return bank


KINDS = {"text": "text", "textarea": "long text", "email": "text", "tel": "text", "url": "text",
         "number": "number", "date": "date", "select": "dropdown", "listbox": "dropdown",
         "combobox": "dropdown", "radio": "choice", "checkbox": "tick box", "ticks": "tick boxes"}


def shape(kind=None, options=None, label=None):
    """How a question is asked, kept beside its answer: the kind (dropdown, choice, tick
    boxes, text) and the choices the form offered, and the question's own words."""
    out = {}
    if kind:
        out["kind"] = KINDS.get(str(kind), str(kind))[:30]
    choices = [" ".join(str(o).split())[:200] for o in (options or []) if str(o).strip()][:40]
    if choices:
        out["options"] = choices
    if label:
        out["asked"] = " ".join(str(label).split())[:300]
    return out


# Answers that are the candidate's to give on one form, never a reusable bank
# entry (Bits 4/9/10): diversity and other personal questions, legal
# declarations and convictions, and anything about another person. The
# candidate's standing answers in Settings are where they may choose to keep
# the personal ones; the bank never decides that for them.
NEVER_BANK = re.compile(
    r"gender|\bsex\b|pronoun|ethnic|\brace\b|racial|disab|veteran|"
    r"sexual orientation|religio|\bbelief\b|date of birth|birth date|"
    r"marital|married|civil status|caring responsib|\bcarer\b|"
    r"criminal|convict|declaration|signature|sign below|legal(ly)? (agree|confirm|declare)|"
    r"referee|emergency contact|next of kin|guardian|spouse",
    re.IGNORECASE)


def bankable(label, section=None):
    """May the candidate's answer to this question be kept for future forms?
    Returns (True, "") or (False, plain reason). Sensitive, legal and
    other-person answers are used on the form they were given for and no
    further."""
    key = input_key(label or "")
    if never_touch(label):
        return False, "a password or verification code: never banked or kept"
    if adjacent.never_bank(label, section):
        return False, ("sensitive onboarding, assessment or referee-consent "
                       "answer: never banked, learned or shared")
    if another_person(label, section):
        return False, "about another person: kept for this application only"
    if declaration_kind(label, {"section": section}) in ("declaration", "talent_pool"):
        return False, "a declaration or opt-in: never banked or reused"
    if sensitive_category(key) or NEVER_BANK.search(str(label or "")) \
            or rule_category(key) in ("convictions", "declaration"):
        return False, "a personal or legal answer: kept for this application only"
    return True, ""


def remember(folder, label, value, kind=None, options=None):
    """Save the candidate's own answer to a form question; it is reused on every portal.
    The question's kind and choices are kept with it when known. Personal,
    legal and other-person answers are refused here, whoever asks: they are
    never banked as reusable (see bankable)."""
    key = input_key(label)
    value = " ".join(str(value).split())
    allowed, why = bankable(label)
    if not allowed:
        return {"question": key, "saved": False, "reason": why}
    if automation_check(label, options, value) or misplaced(label, value, {}):
        return {"question": key, "saved": False}
    if not key or not value or len(value) > 1500:
        raise ValueError("Give the question as shown on the form and a non-empty answer.")
    bank = load_bank(folder)
    earlier = bank.get(key) or {}
    bank[key] = {"value": value, "source": "candidate",
                 **{k: earlier[k] for k in ("kind", "options", "asked") if k in earlier},
                 **shape(kind, options, label)}
    save_bank(folder, bank)
    return {"question": key, "saved": True}


def save_bank(folder, bank):
    path = folder / BANK_FILE
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(bank, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         "utf-8")
    temporary.chmod(0o600)
    desktop.replace(temporary, path)


def candidate_brief(facts, limit=12, letter=True):
    """Evidence for the model: positioning summary, achievements and projects with IDs, roles,
    tools, certifications, education, and the cover letter already written for this job (only
    for open-ended questions: short ones do not need its 2,500 characters)."""
    evidence = facts.profile.get("evidence", {})

    def text(item):
        return item.get("bullet") or item.get("description") or item.get("name") or ""

    bullets = [
        {"id": key, "text": text(item)}
        for key, item in evidence.items()
        if item.get("type") in ("achievement", "project", "promotion") and text(item)
    ][:limit]
    roles = [
        f"{item['title']}, {item['company']} ({item['start']}–{item.get('end') or 'present'})"
        for item in evidence.values()
        if item.get("type") == "role"
    ]
    named = lambda kind: [text(item) for item in evidence.values()  # noqa: E731
                          if item.get("type") == kind and text(item) ][:8]
    positioning = (facts.profile.get("positionings") or [{}])[0]
    summary = (positioning.get("summaries") or [{}])[0].get("text", "")
    return {
        "personal": personal(facts),
        "summary": summary,
        "roles": roles,
        "evidence": bullets,
        "tools": named("tool"),
        "certifications": named("certification"),
        "education": named("education"),
        "languages": facts.profile.get("languages", {}),
        "total_years": total_years(facts.profile),
        **({"cover_letter": (facts.letter_text or "")[:1200]} if letter else {}),
    }


def personal(facts):
    """Who the candidate is, for the questions forms ask about them (name, contact, where they
    live): from their confirmed profile and own answers. Their signature only with their leave."""
    name = " ".join(str(facts.profile.get("name") or "").split())
    contact = [str(v) for v in facts.profile.get("contact", [])]

    def pick(pattern):
        return next((v for v in contact if re.search(pattern, v, re.I)), None)
    out = {
        "full_name": name, "first_name": name.split()[0] if name else None,
        "last_name": " ".join(name.split()[1:]) or None,
        "email": facts.get("email") or pick(r"@"), "phone": facts.get("phone") or pick(r"^\+?[\d ()-]{7,}$"),
        "city": facts.get("city") or facts.get("address"),
        "linkedin": facts.get("linkedin") or pick(r"linkedin"),
        "website": facts.get("website") or pick(r"https?://(?!.*linkedin)|www\."),
        "nationality": facts.get("nationality"),
        "may_sign_declarations": bool(facts.get("sign_declarations")),
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def brief_mark(facts):
    """A short fingerprint of what the model is told about the candidate: a question it could not
    answer is asked again once this changes (new details, a new setting), never otherwise."""
    import hashlib  # noqa: PLC0415

    try:
        text = json.dumps(candidate_brief(facts, letter=False), sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 - a partial profile: no fingerprint, nothing asked again
        return None
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def validator(questions, facts, salvage=None):
    """Check the model's answers one question at a time.

    A bad answer (not one of the options, an invented number, too long) is named in the
    error so the model can correct it on the retry, but the answers that did check out are
    kept in `salvage`: if every retry still carries one bad answer, the good ones are used
    and only the bad question is left to the candidate, instead of the whole batch failing.
    """
    allowed_ids = set(facts.profile.get("evidence", {}))
    numbers = set(re.findall(r"\d+(?:[.,]\d+)?", json.dumps(candidate_brief(facts))))
    numbers |= set(re.findall(r"\d+(?:[.,]\d+)?", json.dumps(facts.job)))

    def validate(result):
        answers = result.get("answers") if isinstance(result, dict) else None
        if not isinstance(answers, list):
            raise TypeError('Return {"answers": [...]}.')
        by_key, errors = {}, []
        for item in answers:
            if not isinstance(item, dict) or not item.get("key"):
                errors.append("every answer needs its question key")
            elif item["key"] in by_key:
                errors.append(f"{item['key']}: answered twice; answer each key once")
            else:
                by_key[item["key"]] = item
        wanted = {question["key"] for question in questions}
        for key in sorted(set(by_key) - wanted):
            errors.append(f"{key}: not one of the questions; answer only the listed keys")
        checked = {}
        for question in questions:
            item = by_key.get(question["key"])
            if item is None:
                errors.append(f"{question['key']}: missing; return one answer per question key")
                continue
            try:
                value = item.get("value")
                if value in (None, "", "UNKNOWN"):
                    checked[question["key"]] = None
                    continue
                if not isinstance(value, str):
                    raise TypeError(f"{question['key']}: value must be a string.")
                value = " ".join(value.split()) if question["type"] != "textarea" else value.strip()
                if question.get("options"):
                    chosen = pick_option(question["options"], value)
                    if chosen is None:
                        raise ValueError(
                            f"{question['key']}: choose one of the listed options exactly.")
                    value = chosen
                if len(value) > question["max_chars"]:
                    raise ValueError(
                        f"{question['key']}: keep it under {question['max_chars']} characters.")
                if set(item.get("evidence_ids") or []) - allowed_ids:
                    raise ValueError(f"{question['key']}: cite only evidence IDs from the payload.")
                unsupported = set(re.findall(r"\d+(?:[.,]\d+)?", value)) - numbers
                if unsupported and not question.get("options"):
                    raise ValueError(
                        f"{question['key']}: numbers {sorted(unsupported)} are not in the evidence.")
                if never_touch(question.get("label") or question["key"]):
                    raise ValueError(
                        f"{question['key']}: a password or code is never answered.")
                if declaration_kind(question.get("label") or question["key"]) \
                        in ("declaration", "talent_pool"):
                    raise ValueError(
                        f"{question['key']}: a declaration or opt-in is never answered.")
                if re.search(r"https?://|www\.|@", value):
                    raise ValueError(f"{question['key']}: no links or email addresses.")
            except (TypeError, ValueError) as error:
                errors.append(str(error))
                continue
            checked[question["key"]] = {
                "value": value,
                "confidence": item.get("confidence", "low"),
            }
        if salvage is not None:
            for key, item in checked.items():
                if item:  # a later good answer replaces an earlier one; UNKNOWN never does
                    salvage[key] = item
        if errors:
            raise ValueError(" ".join(errors)[:600])
        return checked

    return validate


SANCTIONED = {
    "cuba": "CU", "iran": "IR", "north korea": "KP", "syria": "SY", "russia": "RU",
    "belarus": "BY", "crimea": "UA-43", "donetsk": "UA-14", "luhansk": "UA-09",
}
COUNTRY_CODES = {"pakistan": "PK", "pakistani": "PK", "united states": "US", "u s": "US",
                 "american": "US", "india": "IN", "indian": "IN", "canada": "CA",
                 "canadian": "CA", "united kingdom": "GB", "british": "GB"}


def _code(value):
    value = fold_words(value)
    return COUNTRY_CODES.get(value) or (value.upper() if len(value) == 2 else value)


def export_tick(label, facts):
    """Export-control checkboxes ("Citizen or permanent resident of Cuba, Iran…", "U.S.
    citizen", "Granted citizenship in a country other than…") answered from the candidate's
    nationality and home country. True: tick, False: leave, None: not this kind of box."""
    text = fold_words(label)
    nationality = _code(facts.get("nationality") or "")
    home = _code(str(facts.get("city") or facts.profile.get("city") or "").split(",")[-1]) or nationality
    if not nationality:
        return None
    listed = {code for name, code in SANCTIONED.items() if name in text}
    if re.search(r"(citizen|national|permanent resident|resident) of", text) and listed:
        if "ordinarily a resident" in text:
            return home in listed
        return nationality in listed
    if re.search(r"\bu s (citizen|non citizen national|permanent resident)|in the u s\b", text):
        return nationality == "US"
    if "granted citizenship in a country other than" in text:
        return nationality not in listed
    if "granted permanent residency in a country other than" in text:
        return False  # a citizen of their own country holds no other permanent residency
    if re.fullmatch(r"none of (the above|these( apply( to me)?)?)", text):
        return "NONE"
    if text.startswith("not applicable") and "none of the above" in text:
        return "NA"  # follow-up box: ticked when "None of the above" was chosen before
    return None


def note_sponsorship_question(field, facts):
    """Keep the fact that this employer's form asks about sponsorship (evidence that it
    considers applicants who need it). Never stops an application."""
    try:
        from . import sponsors  # noqa: PLC0415
        from .db import data_root  # noqa: PLC0415

        if not Path(facts.folder).resolve().is_relative_to(data_root().resolve()):
            return  # a folder outside the data root (a test, a dry run) leaves no evidence
        sponsors.note_form(facts.job.get("company"), facts.job.get("country"),
                           str(field.get("label", "")), facts.job.get("apply_url"))
    except (sqlite3.Error, OSError, AttributeError, TypeError, ValueError):
        pass


def resolve(fields, facts, *, host=None, invoker=hosts.invoke, log=None, earlier=None,
            unknown=None, best=False):
    """Return ({label: value}, report). The report lists the source of each answer and parks."""
    bank = load_bank(facts.folder)
    answers, report, questions = {}, {"bank": 0, "rules": 0, "model": 0, "paraphrase": 0, "guessed": [],
                                      "confidence": {}, "parked": [],
                                      "brief": brief_mark(facts)}, []
    seen = set()
    sources = {}  # label -> "bank" (the candidate's own), "rules", "model" (the AI) or "earlier"
    # checkbox groups of export-control statements: tick what is true, "None" only if nothing is
    groups, done_groups = {}, set()
    for field in fields:
        if field["type"] == "checkbox" and not never_touch(field["label"], field):
            verdict = export_tick(field["label"], facts)
            if verdict is not None:
                groups.setdefault(field.get("group") or "", []).append((field, verdict))
    # "None of the above" only inside a real export-control group: at least
    # one sibling statement about citizenship/sanctioned countries, or a
    # section that names export controls. A lone "None of the above" in any
    # other group (skills, benefits, availability) is never ticked here.
    def _export_context(members):
        if any(v in (True, False) for _f, v in members):
            return True
        return any(re.search(r"export control|itar|\bear\b|citizenship status|"
                             r"sanctioned|u s person", input_key(
                                 str(f.get("section") or "") + " " + str(f.get("label") or "")))
                   for f, _v in members)
    groups = {name: members for name, members in groups.items()
              if _export_context(members)}
    chose_none = False
    for field in fields:
        if field["type"] == "radio" and field.get("options") \
                and not never_touch(field["label"], field):
            verdicts = [(option, export_tick(option, facts)) for option in field["options"]]
            if not any(v in (True, False) for _, v in verdicts) and not re.search(
                    r"export control|itar|citizenship status|sanctioned",
                    input_key(str(field.get("section") or "") + " "
                              + str(field.get("label") or ""))):
                continue  # a bare "None of the above" choice, no export context
            na = [o for o, v in verdicts if v == "NA"]
            ticked = [o for o, v in verdicts if v is True]
            none = [o for o, v in verdicts if v == "NONE"]
            chosen = na[0] if chose_none and na else ticked[0] if ticked else none[0] if none else None
            chose_none = chose_none or (chosen is not None and chosen in none)
            if chosen:
                answers[field["label"]] = chosen
                report["rules"] += 1
                seen.add(input_key(field["label"]))
    for members in groups.values():
        not_applicable = [f for f, v in members if v == "NA"][:1]
        if chose_none and not_applicable:  # a follow-up to "None of the above": not applicable
            ticked = not_applicable
        else:
            ticked = [f for f, v in members if v is True]
            if not ticked:
                ticked = [f for f, v in members if v == "NONE"][:1]
                chose_none = chose_none or bool(ticked)
        for field in ticked:
            answers[field["label"]] = "yes"
            report["rules"] += 1
        for field, _ in members:
            seen.add(input_key(field["label"]))
        done_groups |= {f.get("group") for f, _ in members}
    seen_context = {}  # label key -> (section, type, options) first seen
    for field in fields:
        if field["type"] == "file":
            continue
        key = input_key(field["label"])
        if never_touch(field["label"], field):
            # C1: parked before bank/rules/AI, whatever the label also
            # mentions ("Email verification code" is not an email box)
            if ("never-touch", key, field.get("section")) not in seen:
                seen.add(("never-touch", key, field.get("section")))
                report["parked"].append({"label": field["label"],
                                         "reason": "NEVER_TOUCH",
                                         "why": NEVER_TOUCH_WHY})
            continue
        if re.search(r"\bcode\b", key) and not re.search(
                r"\b(country|calling|dial|dialling|phone|postal|zip|area) code\b",
                key):
            # a code box ("security clearance code", "email code") is
            # never answered by a paraphrase rule either
            if ("never-touch", key, field.get("section")) not in seen:
                seen.add(("never-touch", key, field.get("section")))
                report["parked"].append({"label": field["label"],
                                         "reason": "NEVER_TOUCH",
                                         "why": NEVER_TOUCH_WHY})
            continue
        kind_of_declaration = declaration_kind(field["label"], field)
        if kind_of_declaration == "declaration" and \
                field["type"] in ("text", "textarea") and \
                rule_category(key) == "declaration":
            kind_of_declaration = None  # typed signature: leave checked by the rule
        if kind_of_declaration in ("declaration", "talent_pool"):
            # Hard gate before bank/rules/AI/export: the privacy setting
            # never ticks these. Talent-pool retention answers only under
            # its own explicit opt-in setting.
            opted_in = bool(facts.settings.get("talent_pool_ok")
                            or facts.get("talent_pool_ok")
                            or facts.settings.get("keep_details_for_future_roles")
                            or facts.get("keep_details_for_future_roles"))
            if kind_of_declaration == "talent_pool" and opted_in:
                value = "yes" if field["type"] == "checkbox" else \
                    yes_no(field.get("options") or [], True)
                if value:
                    answers[field["label"]] = value
                    report["rules"] += 1
                    seen.add(key)
                    continue
            if key and ("declaration", key, field.get("section")) not in seen:
                seen.add(("declaration", key, field.get("section")))
                seen.add(key)
                if field.get("required"):
                    report["parked"].append({
                        "label": field["label"],
                        "reason": "NEEDS_DECLARATION"
                        if kind_of_declaration == "declaration" else "NEEDS_OPT_IN",
                        "why": DECLARATION_WHY
                        if kind_of_declaration == "declaration" else TALENT_POOL_WHY})
            continue
        # Adjacent steps (Bit 15): assessments, sensitive onboarding,
        # referee consent and slot choice park before bank/rules/AI —
        # never answered, never learned from. Page kind from the section
        # the field sits in; the field's own words can park it anywhere.
        adjacent_why = adjacent.park_reason(
            field, adjacent.classify(field.get("section") or ""))
        if key and adjacent_why:
            if ("adjacent", key, field.get("section")) not in seen:
                seen.add(("adjacent", key, field.get("section")))
                report["parked"].append({"label": field["label"],
                                         "reason": "ADJACENT_STEP",
                                         "why": adjacent_why})
            continue
        if key and another_person(field["label"], field.get("section")):
            # a referee's or emergency contact's details: never the candidate's own, never the AI's
            if ("other", key, field.get("section")) not in seen:
                seen.add(("other", key, field.get("section")))
                report["parked"].append({"label": field["label"], "reason": "NEEDS_ANOTHER_PERSON",
                                         "why": ANOTHER_PERSON_WHY})
            continue
        if key and key not in seen and automation_check(field["label"], field.get("options")):
            seen.add(key)  # who is at the form: only the candidate answers this
            report["parked"].append({"label": field["label"], "reason": "AUTOMATION_QUESTION"})
            continue
        if not key:
            continue
        context = (input_key(field.get("section") or ""), field.get("type"),
                   tuple(input_key(o) for o in field.get("options") or []))
        if key in seen:
            if seen_context.get(key) not in (None, context) and \
                    ("duplicate", key, context) not in seen:
                seen.add(("duplicate", key, context))
                report["parked"].append(
                    {"label": field["label"], "reason": "DUPLICATE_LABEL",
                     "why": "the same question words in a different part "
                            "of the form: only you can say whether it asks "
                            "the same thing"})
            continue
        seen.add(key)
        seen_context[key] = context
        if "sponsor" in key:
            note_sponsorship_question(field, facts)
        sensitive = sensitive_category(key)
        if sensitive:
            value = sensitive_answer(sensitive, field, facts)
            if value:
                answers[field["label"]] = value
                report["rules"] += 1
                if sensitive in getattr(facts, "inferred", {}):
                    sources[field["label"]] = "inferred"
            elif field.get("required"):
                report["parked"].append({"label": field["label"], "reason": "SENSITIVE_QUESTION"})
            continue
        tried = input_key(field.get("tried") or "")
        saved, entry = None, {}
        if key in bank and bank[key].get("value"):
            saved, entry = pick_option(field.get("options"), bank[key]["value"]), bank[key]
        if not saved:
            saved, entry = same_meaning_entry(bank, key, field.get("options"))
        if not saved and not field.get("error"):
            saved, entry, score = understand.bank_match(
                bank, field["label"], field.get("options"), field.get("section"))
            if saved:
                report["confidence"][field["label"]] = score
        if saved and declaration_kind(field["label"], field) in (
                "declaration", "talent_pool"):
            saved, entry = None, {}  # a banked agree is never reused
        refused = bool(field.get("error"))  # the form showed an error for its answer: the AI corrects it
        if refused and tried and key in bank and input_key(bank[key].get("value") or "") == tried:
            understand.record_outcome(facts.folder, field["label"], verified=False)
            bank = load_bank(facts.folder)  # a learned rule the form refused is retired
        if saved and not refused and (not tried or input_key(saved) != tried):
            answers[field["label"]] = saved
            report["bank"] += 1
            # an answer the AI wrote earlier and kept in the bank is still the AI's
            by_ai = str(entry.get("source", "")).startswith("model")
            sources[field["label"]] = "model" if by_ai else "bank"
            continue
        category = None if refused else rule_category(key)
        if not category and not refused and fieldkind.weak(field, key):
            category = fieldkind.kind(field)  # what the page coded the box as (autocomplete)
        paraphrased = False
        if not category and not refused:
            category, score = understand.classify(field["label"], field)
            paraphrased = bool(category)
            if category:
                report["confidence"][field["label"]] = score
        learned = False
        if not category and not refused:
            # learned structure (Bit 9): this wording was verified as that
            # kind on a form before — the worker decides, no AI call
            from urllib.parse import urlsplit  # noqa: PLC0415

            form_host = urlsplit(str(facts.job.get("apply_url")
                                     or facts.job.get("url") or "")).hostname or ""
            category = structure.question_category(
                facts.folder, field["label"], host=form_host)
            learned = bool(category)
        if category:
            verdict = guard(field, facts)  # asked in the negative, or two questions in one
            if verdict and verdict[0] == "answer" and (not tried or input_key(verdict[1]) != tried):
                answers[field["label"]] = verdict[1]
                report["rules"] += 1
                if learned:
                    report["learned"] = report.get("learned", 0) + 1
                    sources[field["label"]] = "learned"
                continue
            if verdict:
                if field.get("required"):
                    why = verdict[1] if verdict[0] == "park" else NEGATIVE_WHY
                    report["parked"].append({"label": field["label"], "reason": "NEEDS_YOUR_ANSWER",
                                             "why": why})
                continue
            value = rule_answer(category, field, facts)
            if value and (not tried or input_key(value) != tried):
                answers[field["label"]] = value
                report["rules"] += 1
                inferred_keys = {"nationality": "nationality",
                                 "driving_licence": f"driving_licence.{facts.job.get('country','').upper()}",
                                 "sponsorship": "needs_sponsorship.default",
                                 "work_authorisation": "needs_sponsorship.default"}
                if inferred_keys.get(category) in getattr(facts, "inferred", {}) \
                        and not facts.get("nationality" if category == "nationality"
                                      else "needs_sponsorship"):
                    sources[field["label"]] = "inferred"
                if paraphrased:
                    report["paraphrase"] += 1
                if learned:
                    report["learned"] = report.get("learned", 0) + 1
                    sources[field["label"]] = "learned"
                continue
            if category in ("privacy", "salary", "current_salary", "sponsorship", "work_authorisation",
                            "convictions", "declaration"):
                if field.get("required"):
                    report["parked"].append(
                        {"label": field["label"], "reason": f"NEEDS_{category.upper()}"}
                    )
                continue
        if field["type"] not in ("text", "textarea", "select", "combobox", "radio", "number"):
            if field.get("required"):
                report["parked"].append({"label": field["label"], "reason": "UNSUPPORTED_FIELD"})
            continue
        questions.append(
            {
                "key": key,
                "label": field["label"],
                "type": field["type"],
                "options": field.get("options") or [],
                "required": bool(field.get("required")),
                "max_chars": min(int(field.get("max_chars") or 0) or 10**6, limit_in(field.get("error")),
                                 max(1500 if field["type"] == "textarea" else 200,
                                     # an answer the form refused is corrected, not shortened
                                     len(str(field.get("tried") or "")) if field.get("error") else 0)),
                # what the form says around the question, an answer it could not take, and
                # the error it showed for that answer
                **{name: " ".join(str(field[name]).split())[:300]
                   for name in ("hint", "section", "error") if field.get(name)},
                **({"tried": str(field["tried"])[:8000]} if field.get("tried") else {}),
            }
        )
    if questions and earlier:  # written for this application before: no new model call
        kept, known = [], {input_key(label): value for label, value in earlier.items()}
        for question in questions:
            value = earlier.get(question["label"]) or known.get(question["key"])
            if not value and not question.get("error"):
                # the same question in other words, answered ahead for this
                # application (Bit 5): reused only at the bank's strict
                # paraphrase threshold, with a clear margin, never a trap
                pseudo = {label: {"value": text} for label, text in earlier.items() if text}
                value, _entry, _score = understand.bank_match(
                    pseudo, question["label"], question.get("options"),
                    question.get("section"))
            if value and question.get("tried") and input_key(value) == input_key(question["tried"]):
                value = None  # the form could not take it: asked again with its real choices
            if question.get("error"):
                value = None  # the form showed an error for it: the AI corrects it
            if value and misplaced(question["label"], value, {**earlier, "phone": facts.get("phone") or ""}):
                value = None
            value = value and pick_option(question.get("options"), value)
            if value:
                answers[question["label"]] = value
                report["bank"] += 1
                sources[question["label"]] = "earlier"
            else:
                kept.append(question)
        questions = kept
    if questions and unknown:  # the model could not answer these last time: not asked again
        asked = {input_key(label) for label in unknown}
        for question in [q for q in questions if q["key"] in asked]:
            if question["required"]:
                report["parked"].append({"label": question["label"], "reason": "UNANSWERED"})
        questions = [q for q in questions if q["key"] not in asked]
    if host and questions and not best and not any(q["required"] or q.get("error") for q in questions):
        questions = []  # only optional questions are left: not worth a model call
        # (an answer the form refused is always corrected: it is in the form already)
    if questions and host:
        # Short questions and written answers are asked apart, in small batches: a slow or
        # failing essay call never holds up (or sinks) a yes/no, one batch timing out parks
        # only its own questions, and each call stays small enough to answer quickly.
        batches = []
        for open_ended, size in ((False, 20), (True, 5)):  # fewer calls: each carries ~14k Codex overhead
            group = [q for q in questions if (q["type"] == "textarea") == open_ended]
            batches += [(open_ended, group[i:i + size]) for i in range(0, len(group), size)]
        for open_ended, batch in batches:
            kind = "answer_question_long" if open_ended else "answer_question"
            payload = {
                "job": {
                    "title": facts.job.get("title"),
                    "company": facts.job.get("company"),
                    "requirements": facts.job.get("requirements", [])[:8],
                },
                "candidate": candidate_brief(facts, letter=open_ended),
                "questions": batch,
                # the candidate pressed "Fill the rest with the AI" (upstream
                # 0728f3a): its most reasonable answers, marked and never banked
                **({"best_guess": True} if best else {}),
            }
            salvage = {}
            try:
                stage.say(f"Asking the AI to answer {len(batch)} "
                          f"question{'s' if len(batch) != 1 else ''}")
                result, tier = hosts.ask(
                    kind, payload, validator(batch, facts, salvage),
                    host=host, ref=facts.job.get("title"), log=log, invoker=invoker)
            except hosts.TaskFailed:
                result, tier = salvage, None  # the answers that checked out still count
            except (hosts.HostError, hosts.HostLimit) as error:
                report["ai_error"] = hosts.classify_error(error)[0]
                # The writer timed out, crashed or is used up: the deterministic answers
                # already found still fill the form, and these questions park with a reason
                # instead of the whole fill breaking. Not "unknown": asked again next time.
                result, tier = salvage, None
                report["ai_failed"] = report.get("ai_failed", 0) + len(batch)
            for question in batch:
                item = result.get(question["key"])
                if item and automation_check(question["label"], question.get("options"),
                                              item.get("value")):
                    item = None
                # A choice, number or date the model itself is unsure of is never filled
                # silently (it could be sent unseen): it parks for the candidate. Written
                # answers are kept: they are read in review and never banked.
                unsure = item and item.get("confidence") != "high" and question["type"] in (
                    "select", "combobox", "radio", "number", "date")
                # Only when the candidate explicitly asked the AI to fill the
                # rest is an unsure answer filled at all: outlined as the AI's
                # to check, never banked or learned (below), never kept.
                guessed = bool(item and best and item.get("confidence") != "high")
                if item and (not unsure or best):
                    answers[question["label"]] = item["value"]
                    report["model"] += 1
                    sources[question["label"]] = "model"
                    if guessed:
                        report["guessed"].append(question["label"])
                    if item["confidence"] == "high" and not best and question["type"] != "textarea":
                        # verified AI answer -> bank + safe worker rule where the
                        # category allows; otherwise the exact question only
                        category, _ = understand.classify(question["label"], question)
                        if understand.learn(facts.folder, question["label"],
                                            item["value"], category=category,
                                            tier=tier, field=question):
                            bank = load_bank(facts.folder)
                        else:
                            bank[question["key"]] = {
                                "value": item["value"], "source": f"model:{tier}",
                                **shape(question.get("type"), question.get("options"),
                                        question.get("label"))}
                else:
                    if not report.get("ai_failed"):
                        report.setdefault("unknown", []).append(question["label"])
                    if question["required"]:
                        parked = {"label": question["label"],
                                  "reason": "LOW_CONFIDENCE" if unsure else "UNANSWERED"}
                        if report.get("ai_failed") and not unsure:
                            parked["why"] = "the AI did not answer in time: this one is left for you"
                        if unsure:
                            parked["why"] = ("the AI was not sure of this one, so it is left "
                                             "for you rather than guessed")
                        report["parked"].append(parked)
        save_bank(facts.folder, bank)
    else:
        report["parked"] += [
            {"label": question["label"], "reason": "UNANSWERED"}
            for question in questions
            if question["required"]
        ]
    report["sources"] = {label: sources.get(label, "rules") for label in answers}
    return answers, report


def cv_summary(folder, app_id):
    """The profile summary of the CV written for this job (for "tell us about yourself")."""
    path = folder / "applications" / app_id / "doc-model.json"
    try:
        blocks = json.loads(path.read_text("utf-8"))["cv"]["blocks"]
    except (OSError, ValueError, KeyError):
        return ""
    for index, block in enumerate(blocks[:-1]):
        if block["type"] == "heading" and "summary" in block["text"].casefold():
            return blocks[index + 1]["text"] if blocks[index + 1]["type"] == "paragraph" else ""
    return ""


def letter_text(folder, app_id):
    path = folder / "applications" / app_id / "doc-model.json"
    if not path.is_file():
        return ""
    blocks = json.loads(path.read_text("utf-8"))["letter"]["blocks"]
    start = next((i for i, b in enumerate(blocks) if b["type"] == "title_line"), -1) + 1
    return "\n\n".join(
        b["text"] for b in blocks[start:] if b["type"] in ("paragraph", "signoff", "signature")
    )


LIMIT = re.compile(r"(?:longer than|more than|exceed|maximum(?: of)?|max\.?|up to|at most|limit(?:ed)? to)"
                   r"\s*(\d[\d,.]*)\s*(?:characters|chars|letters)|(\d[\d,.]*)\s*(?:characters|chars)"
                   r"\s*(?:max(?:imum)?|or (?:less|fewer))", re.I)


def limit_in(error):
    """The most characters a form's error message allows ("The value cannot be longer than
    4000 characters" -> 4000), a little under it so the answer fits; no limit without one."""
    found = LIMIT.search(str(error or ""))
    if not found:
        return 10**6
    figure = int(re.sub(r"[,.]", "", found.group(1) or found.group(2)) or 0)
    return max(figure - max(20, figure // 50), 1) if figure else 10**6


def resolver_for(folder, app_id, *, host, invoker=hosts.invoke):
    """Build the callable the portal uses to answer a live form for one application."""
    with transaction(folder) as connection:
        row = connection.execute(
            "SELECT j.job_json, p.profile_json FROM applications a JOIN jobs j ON j.id = a.job_id "
            "JOIN profile_revisions p ON p.digest = a.profile_digest WHERE a.id = ?",
            (app_id,),
        ).fetchone()
    facts = Facts(
        folder,
        json.loads(row["profile_json"]),
        json.loads(row["job_json"]),
        letter_text(folder, app_id),
    )

    def log(kind, ref, host_name, tier, est_in, est_out, outcome):
        with transaction(folder) as connection:
            hosts.record(connection, kind, ref, host_name, tier, est_in, est_out, outcome)

    facts.cv_summary = cv_summary(folder, app_id)
    saved = folder / "applications" / app_id / "answers.json"
    try:  # answers given on an earlier attempt at this same application
        before = json.loads(saved.read_text("utf-8"))
    except (OSError, ValueError):
        before = {}
    earlier, unknown = before.get("answers") or {}, before.get("unknown") or []
    if unknown and before.get("brief") != brief_mark(facts):
        unknown = []  # the model now knows more about the candidate: those questions are asked again

    def answer(fields, best=False):
        # asked by the candidate ("Fill the rest with the AI"): questions it
        # could not answer before are asked again
        values, report = resolve(fields, facts, host=host, invoker=invoker, log=log,
                                 earlier=earlier, unknown=None if best else unknown,
                                 best=best)
        answer.report = report
        return values

    answer.report = None
    return answer
