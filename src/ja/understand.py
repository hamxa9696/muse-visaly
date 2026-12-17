"""Smarter question understanding, worker first (Bits 4 and 16).

A self-contained paraphrase matcher over the question taxonomy and the answer
bank: synonym/multilingual canonicalisation, then TF-IDF cosine over word and
character features against per-category prototype wordings, blended with
RapidFuzz (already a dependency).  No new dependency and no model download:
Model2Vec/fastembed would add a model fetch, native wheels and installer
weight to an offline, 8 GB, Mac+Windows product for a gain this matcher
already covers on job-form wordings; the interface (`classify`,
`bank_match`) is the seam where an embedding scorer could later be swapped
in behind the same thresholds.

Confidence discipline: a paraphrase only fills above `THRESHOLD` with a
clear margin over the runner-up and a distinctive shared word.  Traps
(other person, sensitive, automation check, compound question, essay
barred topics, legal/consent/declaration) never classify here — existing
guards park them.  A wrong fill is worse than a park.
"""

import functools
import math
import re
import unicodedata
from collections import Counter

from rapidfuzz import fuzz

THRESHOLD = 0.55
MARGIN = 0.07
BANK_THRESHOLD = 0.80
BANK_MARGIN = 0.08

STOP = {
    "a", "an", "the", "do", "does", "did", "you", "your", "yours", "are", "is", "be", "in",
    "at", "of", "to", "for", "please", "currently", "can", "would", "will", "have", "has",
    "with", "and", "or", "this", "that", "we", "us", "any", "there", "i", "me", "my", "if",
    "so", "what", "which", "when", "where", "who", "how", "is", "it", "on", "by", "from",
    "sie", "vous", "tu", "je", "ik", "u", "der", "die", "das", "und", "et", "y", "en",
    "de", "la", "le", "el", "het", "een", "van", "voor", "pour", "para", "fur",
}

# Phrase -> canonical words.  Multilingual and synonym wordings forms use for
# the same question; canonicalisation happens before scoring so "Gehalt",
# "prétentions salariales" and "pay you are hoping for" meet "salary".
PHRASES = [
    (r"arbeitserlaubnis|werkvergunning|permis de travail|permiso de trabajo|permiso para trabajar", "work permit"),
    (r"autorise a travailler|autorizado a trabajar|gemachtigd te werken", "authorised work"),
    (r"parrainage de visa|patrocinio de visado|visum sponsoring", "visa sponsorship"),
    (r"benotigen sie ein visum|necesitaras.*visado|heb je sponsoring nodig", "need visa sponsorship"),
    (r"staatsangehorigkeit|nationaliteit|nacionalidad|nationalite\b", "nationality"),
    (r"kundigungsfrist|delai de preavis|plazo de preaviso|opzegtermijn", "notice period"),
    (r"gehaltsvorstellung|pretentions salariales|expectativa salarial|salarisverwachting",
     "salary expectation"),
    (r"berufserfahrung|experience professionnelle|experiencia laboral|werkervaring",
     "professional experience"),
    (r"fuhrerschein|permis de conduire|permiso de conducir|rijbewijs", "driving licence"),
    (r"bereit umzuziehen|pret a demenager|dispuesto a mudarte|bereid te verhuizen",
     "willing relocate"),
    (r"ab wann konnen sie anfangen|a partir de quand pouvez vous commencer|"
     r"cuando podrias incorporarte|vanaf wanneer kun je beginnen", "when start"),
    (r"in welchem ort wohnen sie|ville de residence|ciudad en la que resides|"
     r"in welke plaats woon je", "city live"),
    (r"wie viele jahre|combien d annees|cuantos anos|hoeveel jaar", "how many years"),
    (r"wie lang ist ihre|quel est votre| cual es tu|wat is je", "what is"),
    (r"hiring team|hiring manager", "employer"),
    (r"take up employment|permission to work|permitted to work|entitled to work",
     "authorised work"),
    (r"sponsor a work visa|sponsorship be necessary|need.*sponsorship|sponsorship.*need",
     "need sponsorship"),
    (r"open to moving|happy to move|willing to move|move to the job", "willing relocate"),
    (r"able to begin|able to start|could join|join us|begin work", "start"),
    (r"pay are you hoping|annual pay|desired.*compensation", "salary expectation"),
    (r"earn in your present|present job.*earn|current earnings", "current salary"),
    (r"present employer|organisation you work for|organization you work for", "current employer"),
    (r"present role|current role", "current title"),
    (r"subject did you study|what did you study", "field of study"),
    (r"finish your degree|completed your degree", "graduation"),
    (r"languages can you work|languages do you speak", "languages spoken"),
    (r"come across this|see this vacancy|find this opening", "hear about"),
    (r"happy to travel|open to travel", "willing travel"),
    (r"family work for|anyone in your family", "relatives work company"),
    (r"put forward by an employee|referred by an employee", "employee referral"),
    (r"right for this job|suitable for this role", "good fit"),
    (r"introduction to yourself|introduce yourself", "about yourself"),
    (r"anything further|anything else.*tell", "additional information"),
    (r"name.*official documents|name.*application|put on your application", "full name"),
    (r"best email|email.*reach you|email.*correspondence", "email"),
    (r"contact number|number we can call|telephone number", "phone"),
    (r"city do you live|town of residence|where do you live", "city location"),
    (r"notice do you have to give|notice.*give your employer", "notice period"),
    (r"years have you worked|experience in years", "years experience"),
    (r"qualification you have completed|highest qualification", "education level"),
    (r"university did you attend|school did you attend", "school university"),
    (r"how well do you speak|rate your.*language", "language proficiency"),
    (r"over eighteen|at least eighteen", "over 18"),
    (r"retain your profile|keep your details", "future opportunities talent pool"),
    (r"background screening", "background check"),
    (r"adjustments for the interview|accommodations for the interview", "interview adjustments"),
    (r"draws you to|attracts you to", "interested"),
    (r"street and number", "address"),
    (r"country where you.*reside|country.*currently reside", "country residence"),
    (r"permission to be employed|permission to work", "authorised work"),
    (r"move house|prepared to move", "willing relocate"),
    (r"notice you must serve|serve.*notice|notice.*leaving", "notice period"),
    (r"completed your studies|finish.*studies", "graduation"),
    (r"speaking ability|language ability", "language proficiency"),
    (r"shift pattern|work shifts", "shift work weekends"),
    (r"family employed|family.*organisation|family.*organization", "relatives work company"),
    (r"town or city", "city location"),
    (r"arrange.*(visa|work authorisation|work authorization)|visa.*arrange",
     "need sponsorship"),
    (r"restrictive (covenant|covenants|agreement)|non compete|non solicitation",
     "noncompete"),
    (r"degree subject|main subject", "field of study"),
    (r"full time", "fulltime"),
    (r"part time", "parttime"),
    (r"work for|employed by", "employer"),
    (r"legally allowed|allowed to (work|take)", "authorised work"),
    (r"come to your attention|learn about this", "hear about"),
    (r"bring to|add to (our|the) team|strengths.*team", "good fit contribution"),
    (r"after resigning|work after resign", "notice period"),
    (r"free to join|available to join", "start date"),
    (r"passport issued|issued your passport|country issued", "nationality passport"),
    (r"complete university|completed university|finish university", "graduation"),
    (r"pay you would accept|salary you would accept", "salary expectation"),
    (r"move nearer|relocate nearer", "willing relocate"),
    (r"age 18|reached 18|18 or older", "over 18"),
]

WORDS = {
    "authorised": "authorised", "authorized": "authorised", "permitted": "authorised",
    "eligible": "authorised", "entitled": "authorised", "permission": "permit",
    "remuneration": "salary", "compensation": "salary", "pay": "salary",
    "gehalt": "salary", "salaire": "salary", "salario": "salary", "salaris": "salary",
    "umzug": "relocate", "demenager": "relocate", "mudarte": "relocate",
    "verhuizen": "relocate", "moving": "relocate", "move": "relocate",
    "telefon": "phone", "telefoon": "phone", "telephone": "phone", "handy": "phone",
    "courriel": "email", "correo": "email",
    "wohnort": "city", "ville": "city", "ciudad": "city", "plaats": "city", "town": "city",
    "vorname": "first name", "prenom": "first name", "voornaam": "first name",
    "nachname": "last name", "achternaam": "last name", "apellidos": "last name",
    "citizenship": "nationality",
    "begin": "start", "join": "start", "anfangen": "start", "commencer": "start",
    "incorporarte": "start", "beginnen": "start",
    "organisation": "company", "organization": "company", "employer": "company",
    "vacancy": "job", "opening": "job", "position": "role",
    "fluent": "fluency", "fluently": "fluency",
    "licence": "licence", "license": "licence",
    "screening": "check", "travelling": "travel", "traveling": "travel",
    "attracted": "interested", "eighteen": "18", "altogether": "total",
    "seeking": "desired", "sought": "desired", "seek": "desired",
    "covenants": "noncompete", "covenant": "noncompete",
    "rota": "shift", "nights": "night", "weekends": "weekend",
    "resigning": "notice", "resign": "notice",
    "institution": "university", "appeal": "interested",
    "strengths": "strength", "background": "background",
    "employed": "work", "speaking": "speak", "happy": "willing",
}

# Prototype wordings per category (the taxonomy examples are added at runtime
# for catalogue categories).  Short, distinctive, in forms' own words.
PROTOTYPES = {
    "full_name": ["full name", "name as it appears on official documents",
                  "what name should we put on your application", "legal name"],
    "first_name": ["first name", "given name", "your given name please"],
    "last_name": ["last name", "family name", "surname", "family name as in passport"],
    "email": ["email address", "best email to reach you", "email for correspondence"],
    "phone": ["phone number", "mobile number", "mobile contact details", "contact number mobile preferred",
              "telephone number we can call you on"],
    "linkedin": ["linkedin profile", "linkedin profile link"],
    "website": ["personal website portfolio", "website or portfolio link"],
    "location": ["city location", "which city do you live in", "current town of residence",
                 "where are you based"],
    "located_in": ["are you located in", "are you based in", "do you live in"],
    "work_authorisation": ["authorised to work", "right to work", "work permit",
                           "permitted to take up employment", "hold permission to work"],
    "sponsorship": ["require visa sponsorship", "need sponsorship", "sponsor a work visa",
                    "sponsorship necessary to work"],
    "relocation": ["willing to relocate", "open to moving for this position",
                   "move to the job location if offered"],
    "nationality": ["nationality", "citizenship", "country of citizenship"],
    "citizen": ["are you a citizen or permanent resident"],
    "clearance": ["security clearance"],
    "previous": ["have you worked here before", "previously employed by us"],
    "office": ["work on site in the office hybrid days a week"],
    "notice": ["notice period", "how much notice give your employer"],
    "start_date": ["start date", "when can you start", "earliest date you could join",
                   "available to begin work"],
    "current_salary": ["current salary", "what do you earn in your present job",
                       "salary in your current role"],
    "salary": ["salary expectation", "desired salary", "desired annual compensation",
               "what annual pay are you hoping for"],
    "total_years": ["total years of professional experience",
                    "how many years have you worked professionally in total"],
    "source": ["how did you hear about us", "where did you see this vacancy",
               "how did you come across this opening"],
    "over_18": ["over 18", "are you 18 or older", "age 18 or over"],
    "full_time": ["fulltime employment", "available to work fulltime",
                  "seeking fulltime work"],
    "cover_letter": ["cover letter", "motivation letter", "message to the hiring team"],
}

# Categories paraphrase must never decide: legal/consent/signature/sensitive
# are explicit-only; essays only from the catalogue patterns + textarea gate.
NEVER = {"declaration", "convictions", "privacy", "acknowledge", "talent_pool",
         "background_check", "interview_adjustments"}
ESSAY = {"why_interested", "why_fit", "about_you", "additional_information", "cover_letter"}
BARRED_ESSAY = re.compile(
    r"\b(leav(e|ing)|left|quit|resign|gap|fired|terminat|weakness|fail|mistake|"
    r"conflict|challenge|disagree|change first|improve|first 90 days)", re.I)
COMPOUND = re.compile(
    r"\b(and|or|also)\s+(?=(do|does|are|is|will|would|have|has|can|could|did)\s+you\b)")
BANK_TRAP = re.compile(
    r"\b(referee|emergency|next of kin|guardian|spouse|gender|ethnic|disab|"
    r"passport number|bank account|bank|payment|card number|cvv|sort code|iban|"
    r"date of birth|birth date|dob|children|human or|bot|extension|"
    r"password|passcode|otp|verification code|security code|one time code|"
    r"assessment|test|coding|work sample|case study|exam|quiz|"
    r"declaration|declare|certify|acknowledge|terms and conditions|"
    r"dialling code|dialing code|country code|privacy|consent|screening|background check|i confirm|i declare|i agree)\b", re.I)


def _trap(label, field=None):
    """Never classify/bank-match/learn: never-touch, classify traps (M5),
    assessments and declarations, whatever the paraphrase score says."""
    from . import screening  # noqa: PLC0415

    if screening.never_touch(label, field) or screening.classify_trap(label):
        return True
    return bool(BANK_TRAP.search(fold(label)))


def fold(value):
    """Lower-case, strip accents/punctuation: 'Prétentions' -> 'pretentions'."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.casefold()).split())


@functools.lru_cache(maxsize=4096)
def canonical(value):
    text = fold(value)
    for pattern, replacement in PHRASES:
        text = re.sub(pattern, replacement, text)
    words = []
    for word in text.split():
        words.extend(WORDS.get(word, word).split())
    return " ".join(words)


# Bit 16: deterministic local semantic expansion.  Words that mean the same
# thing on job forms share a concept feature, so "rota", "nights" and
# "weekends" meet the shifts prototypes without a model download.  Concepts
# are derived from the taxonomy's own vocabulary; they are features in the
# same TF-IDF cosine, behind the same thresholds.  A model scorer (e.g.
# Model2Vec) may register behind `register_scorer` as an optional extra,
# but is never required and never downloaded by default: measured on the
# held-out bench, concept expansion closed the gap at zero install cost
# (see docs/FORM-FILLING.md, Bit 16).
CONCEPTS = {
    "pay": {"salary", "remuneration", "compensation", "wage", "earnings", "pay"},
    "desired_pay": {"desired", "expectation", "hoping", "accept", "seeking"},
    "current_pay": {"current", "present", "earn", "earnings"},
    "sponsorship": {"sponsor", "sponsorship", "visa", "arrange"},
    "authorisation": {"authorised", "permit", "permission", "eligible",
                      "entitled", "allowed", "legally"},
    "passport": {"passport", "citizenship", "nationality", "citizen", "issued"},
    "residence": {"live", "living", "residence", "resident", "based", "located", "city", "town"},
    "relocation": {"relocate", "move", "moving", "nearer", "house"},
    "notice": {"notice", "serve", "leaving", "resign", "resigning"},
    "start": {"start", "begin", "join", "available", "free", "earliest",
              "soonest", "date"},
    "experience": {"experience", "years", "professional", "worked", "career",
                   "long"},
    "employer": {"employer", "company", "organisation", "organization", "firm"},
    "education": {"university", "school", "college", "qualification",
                  "education", "degree", "institution"},
    "study": {"study", "studied", "subject", "major", "discipline", "field"},
    "graduation": {"graduation", "graduated", "complete", "completed",
                   "finish", "finished", "year"},
    "language_list": {"languages"},
    "language_level": {"fluency", "fluent", "proficiency", "level", "rate",
                       "ability", "well"},
    "contact_phone": {"phone", "mobile", "telephone", "call", "number"},
    "contact_email": {"email", "mail"},
    "name": {"name", "correspondence", "application", "documents", "legal"},
    "source": {"hear", "learn", "saw", "found", "attention", "advertised",
               "vacancy", "opening"},
    "travel": {"travel", "travelling", "traveling", "trip", "requirement"},
    "driving": {"driving", "licence", "license", "drive", "car", "vehicle"},
    "shifts": {"shift", "shifts", "rota", "weekend", "night", "evening",
               "schedule", "cover"},
    "restriction": {"noncompete", "restrictive", "bound", "restriction",
                    "clause", "limit"},
    "contribution": {"bring", "contribute", "add", "strength", "fit",
                     "suitable", "team", "contribution"},
    "about": {"background", "about", "summary", "introduction", "yourself",
              "profile"},
    "age": {"age", "18", "older", "reached"},
    "referral": {"referral", "referred", "recommend", "recommended",
                 "employee"},
    "employment_type": {"fulltime", "parttime", "permanent", "contract"},
}
_WORD_CONCEPTS = {}
for _concept, _words in CONCEPTS.items():
    for _word in _words:
        _WORD_CONCEPTS.setdefault(_word, []).append(_concept)

# Optional external scorer seam (Bit 16): a callable(label, texts)->0..1
# registered by an optional extra.  Absence is the normal, supported state;
# the concept scorer below is the default and needs no download.
_EXTERNAL_SCORER = None


def register_scorer(scorer):
    """Register an optional embedding scorer, or None to clear it.  It is
    blended only when present; thresholds and traps are unchanged."""
    global _EXTERNAL_SCORER
    _EXTERNAL_SCORER = scorer


def tokens(value):
    return [w for w in canonical(value).split() if w not in STOP and len(w) > 1]


@functools.lru_cache(maxsize=4096)
def _features(value):
    words = tokens(value)
    feats = Counter(words)
    feats.update(" ".join(pair) for pair in zip(words, words[1:]))
    seen_concepts = set()
    for word in words:
        for concept in _WORD_CONCEPTS.get(word, ()):
            if concept not in seen_concepts:
                seen_concepts.add(concept)
                feats[f"concept:{concept}"] += 2
    for word in words:  # character trigrams: spelling/wording wobble
        padded = f"#{word}#"
        feats.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return feats


def _prototypes():
    from . import questions  # noqa: PLC0415 - catalogue examples join the prototypes

    protos = {k: list(v) for k, v in PROTOTYPES.items()}
    for item in questions.catalogue():
        protos.setdefault(item["id"], []).extend(item.get("examples") or [])
    return protos


_CACHE = {}


def _index():
    if "index" not in _CACHE:
        protos = _prototypes()
        docs = {cat: [_features(p) for p in texts] for cat, texts in protos.items()}
        df = Counter()
        for cat_docs in docs.values():
            seen = set()
            for doc in cat_docs:
                seen.update(doc)
            df.update(seen)
        total = max(len(docs), 1)
        idf = {term: math.log((total + 1) / (count + 1)) + 1 for term, count in df.items()}
        _CACHE["index"] = (protos, docs, idf)
    return _CACHE["index"]


def _cosine(left, right, idf):
    dot = sum(left[t] * right[t] * idf.get(t, 1) ** 2 for t in left.keys() & right.keys())
    norm = lambda d: math.sqrt(sum((c * idf.get(t, 1)) ** 2 for t, c in d.items())) or 1  # noqa: E731
    return dot / (norm(left) * norm(right))


def score(label, texts):
    """Similarity of a label to a set of prototype wordings, 0..1."""
    _, _, idf = _index()
    mine, canon = _features(label), canonical(label)
    ranked = sorted(((_cosine(mine, _features(text), idf), text) for text in texts),
                    reverse=True)[:6]  # fuzzy only where cosine says it could matter
    best = max((0.65 * cosine + 0.35 * fuzz.token_set_ratio(canon, canonical(text)) / 100
                for cosine, text in ranked), default=0.0)
    if _EXTERNAL_SCORER is not None:
        try:
            external = float(_EXTERNAL_SCORER(label, texts))
        except Exception:  # an optional extra must never break filling
            external = 0.0
        best = max(best, min(1.0, external))
    return best



def candidates(label, field=None, limit=3):
    """Top category readings [(category, score)], traps excluded.

    Same guards as classify; used by active learning to see what the
    worker was unsure between when a question parks.
    """
    from . import screening  # noqa: PLC0415

    field = field or {}
    key = screening.input_key(label or "")
    if not key or _trap(label, field):
        return []
    if screening.another_person(label, field.get("section")):
        return []
    if screening.sensitive_category(key) or screening.automation_check(
            label, field.get("options")):
        return []
    if COMPOUND.search(key):
        return []
    protos, _, _ = _index()
    ranked = sorted(((score(label, texts), cat) for cat, texts in protos.items()
                     if cat not in NEVER
                     and (cat != "located_in" or field.get("options"))
                     and (cat != "language_level"
                          or field.get("type") in ("select", "radio", "combobox"))
                     and (field.get("type") != "textarea" or cat in ESSAY)
                     and (field.get("type") == "textarea" or cat not in ESSAY
                          or cat == "cover_letter")), reverse=True)
    return [(cat, round(value, 3)) for value, cat in ranked[:limit]]


def propose(label, field=None):
    """Active-learning proposal for a parked question, or None.

    When the worker could not classify but one safe reading stands out
    weakly, the candidate's own answer confirms that reading as a
    structure lesson (Bit 9 rules: wording hash only, sensitive kinds
    never).  Returns {category, confidence, runner_up}.
    """
    from . import structure  # noqa: PLC0415

    category, _ = classify(label, field)
    if category:
        return None  # the worker already knows; nothing to learn
    ranked = candidates(label, field)
    if not ranked:
        return None
    category, confidence = ranked[0]
    runner = ranked[1][1] if len(ranked) > 1 else 0.0
    if category not in structure.SAFE_CATEGORIES:
        return None
    if confidence < 0.40 or confidence - runner < 0.08:
        return None  # too weak or too ambiguous to learn from one answer
    return {"category": category, "confidence": confidence,
            "runner_up": ranked[1][0] if len(ranked) > 1 else None}


def classify(label, field=None):
    """(category, confidence) by paraphrase, or (None, best score).

    Only above THRESHOLD with a margin and a distinctive shared word, and
    never for traps.  Negated questions may classify (the existing guard
    turns the answer round); compound questions never do.
    """
    from . import screening  # noqa: PLC0415 - guards live there; avoid a cycle

    field = field or {}
    key = screening.input_key(label or "")
    if not key or _trap(label, field):
        return None, 0.0
    if screening.another_person(label, field.get("section")):
        return None, 0.0
    if screening.sensitive_category(key) or screening.automation_check(
            label, field.get("options")):
        return None, 0.0
    if COMPOUND.search(key):
        return None, 0.0
    protos, _, _ = _index()
    ranked = sorted(((score(label, texts), cat) for cat, texts in protos.items()
                     if cat not in NEVER
                     and (cat != "located_in" or field.get("options"))
                     and (cat != "language_level"
                          or field.get("type") in ("select", "radio", "combobox"))
                     and (field.get("type") != "textarea" or cat in ESSAY)
                     and (field.get("type") == "textarea" or cat not in ESSAY
                          or cat == "cover_letter")), reverse=True)
    if not ranked:
        return None, 0.0
    best, category = ranked[0]
    runner = ranked[1][0] if len(ranked) > 1 else 0.0
    if category in ESSAY and (field.get("type") not in ("textarea", "text")
                              or BARRED_ESSAY.search(fold(label))):
        return None, best
    if category == "cover_letter" and field.get("type") not in ("textarea", "text"):
        return None, best
    if category == "located_in" and not field.get("options"):
        category = "location"  # a text box asks where, not whether
    shared = set(tokens(label)) & set().union(*(set(tokens(p)) for p in protos[category]))
    if best < THRESHOLD or best - runner < MARGIN or not shared:
        return None, best
    return category, round(best, 3)


def bank_match(bank, label, options=None, section=None):
    """A saved answer to a paraphrase of a banked question: (value, entry, score).

    Stricter than category classification: the exact answer is reused, so
    the wording must be very close, unambiguous, and compatible with this
    form's choices.  Traps and section-mismatched duplicates never match.
    """
    from . import screening  # noqa: PLC0415

    if _trap(label) or screening.another_person(label, section):
        return None, {}, 0.0
    ranked = []
    for saved, entry in (bank or {}).items():
        if not entry.get("value") or entry.get("retired"):
            continue
        if _trap(saved) or screening.negated(saved) != screening.negated(label):
            continue  # H1: a plain answer never answers its negated twin
        if section and entry.get("section") and fold(entry["section"]) != fold(section):
            continue  # same words, different part of the form: another question
        ranked.append((score(label, [saved]), saved, entry))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked:
        return None, {}, 0.0
    best, _, entry = ranked[0]
    runner = ranked[1][0] if len(ranked) > 1 else 0.0
    if best < BANK_THRESHOLD or best - runner < BANK_MARGIN:
        return None, {}, best
    value = screening.pick_option(options, entry["value"]) if options else entry["value"]
    return (value, entry, round(best, 3)) if value else (None, {}, best)


# --- learning loop -----------------------------------------------------------
SAFE_LEARN = None  # filled below: every category except NEVER/ESSAY/sensitive


def learnable(category, field, label=""):
    """Whether a verified AI answer may become a reusable worker rule."""
    if label and _trap(label, field):
        return False
    if not category or category in NEVER or category in ESSAY:
        return False
    if (field or {}).get("type") == "textarea":
        return False
    return True


def learn(folder, label, value, *, category, tier, field):
    """Bank a high-confidence verified AI answer as a worker rule with provenance.

    Returns True when learned.  Other-person, sensitive, legal/consent and
    essay answers are never learned as reusable rules.
    """
    from . import screening  # noqa: PLC0415

    if not learnable(category, field, label):
        return False
    if screening.another_person(label, (field or {}).get("section")):
        return False
    if screening.sensitive_category(screening.input_key(label)):
        return False
    bank = screening.load_bank(folder)
    key = screening.input_key(label)
    earlier = bank.get(key) or {}
    if earlier.get("source") == "candidate":
        return False  # the candidate's own answer always wins
    bank[key] = {
        "value": value, "source": f"model:{tier}", "category": category,
        "confidence": "high", "uses": int(earlier.get("uses") or 0),
        "failures": int(earlier.get("failures") or 0),
        **screening.shape((field or {}).get("type"), (field or {}).get("options"), label),
        **({"section": field["section"]} if (field or {}).get("section") else {}),
    }
    screening.save_bank(folder, bank)
    return True


def record_outcome(folder, label, verified):
    """Decay/rollback: a learned rule the form refuses is retired at once.

    Candidate answers are never retired by this.  Returns the action taken.
    """
    from . import screening  # noqa: PLC0415

    bank = screening.load_bank(folder)
    key = screening.input_key(label)
    entry = bank.get(key)
    if not entry or not str(entry.get("source", "")).startswith("model"):
        return None
    if verified:
        entry["uses"] = int(entry.get("uses") or 0) + 1
        action = "used"
    else:
        entry["failures"] = int(entry.get("failures") or 0) + 1
        entry["retired"] = True
        entry["confidence"] = "retired"
        action = "retired"
    screening.save_bank(folder, bank)
    return action
