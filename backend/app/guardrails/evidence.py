"""Deterministic, standard-library evidence matching.

Matching is lexical and deliberately conservative: anything it cannot confirm is
reported so a clinician reviews it. It does not understand clinical meaning.
"""

import re
import unicodedata

_STOPWORDS = frozenset(
    "the and for with was were has had have this that from are but his her their "
    "patient pt reports reported states stated says said also over into onto per "
    "which who whom been being than then there them they she him its our you your "
    "today day days week weeks month months year years ago".split()
)
_NEGATION_CUES = frozenset(
    "no not denies denied deny without negative absent nil none never stopped "
    "discontinued".split()
)
_HEDGE_WORDS = frozenset(
    "possible possibly probable probably likely unlikely suspected suspect query "
    "queried differential perhaps maybe might uncertain unclear presumed".split()
)
_HEDGE_PHRASES = ("rule out", "r/o", "cannot exclude", "can't exclude", "may be", "?")
_LATERALITY = {"left": "left", "right": "right", "bilateral": "bilateral", "both": "bilateral"}
_NUMBER_WORDS = {
    word: str(index)
    for index, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_NEGATION_WINDOW = 4


def normalize(text: str) -> str:
    """Lower-case, unify Unicode, split ``500mg`` -> ``500 mg``, drop punctuation."""
    text = unicodedata.normalize("NFKC", text).lower()
    # Contractions carry negation: "doesn't" -> "does not", "haven't" -> "have not".
    text = re.sub(r"n['’]t\b", " not", text)
    text = re.sub(r"(\d)([a-z])", r"\1 \2", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    text = re.sub(r"[^a-z0-9.%/\s]", " ", text)
    return " ".join(text.split())


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def _stem(token: str) -> str:
    return token[:-1] if len(token) > 3 and token.endswith("s") else token


def contains_phrase(phrase: str, text: str) -> bool:
    """Whole-word, normalised containment."""
    needle = normalize(phrase)
    return bool(needle) and f" {needle} " in f" {normalize(text)} "


def content_terms(text: str) -> list[str]:
    return [
        token
        for token in tokens(text)
        if len(token) >= 3
        and not token.replace(".", "").isdigit()
        and token not in _STOPWORDS
        and token not in _NEGATION_CUES
        and token not in _HEDGE_WORDS
    ]


def term_support(statement: str, evidence: str) -> tuple[int, int]:
    """Return (supported, total) content terms of the statement found in the evidence."""
    available = {_stem(token) for token in tokens(evidence)}
    terms = content_terms(statement)
    return sum(1 for term in terms if _stem(term) in available), len(terms)


def numbers(text: str) -> set[str]:
    found = set(re.findall(r"\d+(?:\.\d+)?", normalize(text)))
    found.update(_NUMBER_WORDS[t] for t in tokens(text) if t in _NUMBER_WORDS)
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in found}


_TIME_UNITS = {
    "minute": "minute", "minutes": "minute", "min": "minute", "mins": "minute",
    "hour": "hour", "hours": "hour", "hr": "hour", "hrs": "hour",
    "day": "day", "days": "day", "daily": "day",
    "week": "week", "weeks": "week", "weekly": "week", "fortnight": "fortnight",
    "month": "month", "months": "month", "monthly": "month",
    "year": "year", "years": "year", "yearly": "year",
}


def time_units(text: str) -> set[str]:
    """Time units named in the text ("3 days" -> {"day"}). Units are stopwords for term
    matching, so they are compared separately: "three weeks" is not "three days"."""
    return {_TIME_UNITS[t] for t in tokens(text) if t in _TIME_UNITS}


def laterality(text: str) -> set[str]:
    return {_LATERALITY[t] for t in tokens(text) if t in _LATERALITY}


def has_negation(text: str) -> bool:
    return any(t in _NEGATION_CUES for t in tokens(text))


def has_hedge(text: str) -> bool:
    lowered = text.lower()
    return any(t in _HEDGE_WORDS for t in tokens(text)) or any(
        phrase in lowered for phrase in _HEDGE_PHRASES
    )


def negates_terms(statement: str, evidence: str) -> bool:
    """True if a statement term appears in the evidence shortly after a negation cue."""
    terms = {_stem(t) for t in content_terms(statement)}
    evidence_tokens = tokens(evidence)
    for index, token in enumerate(evidence_tokens):
        if _stem(token) in terms:
            window = evidence_tokens[max(0, index - _NEGATION_WINDOW) : index]
            if any(cue in _NEGATION_CUES for cue in window):
                return True
    return False


_ABSENCE_TOPICS = {
    "allergies": ("allerg", "nkda", "nka"),
    "medications": ("medic", "tablet", "drug", "pill", "prescri"),
    "conditions": ("history", "condition", "illness", "pmh", "problem", "diagnos"),
}


def states_absence(category: str, text: str) -> bool:
    """True if the text negates the category, e.g. "denies any allergies"."""
    words = tokens(text)
    if category == "allergies" and {"nkda", "nka"} & set(words):
        return True
    topics = _ABSENCE_TOPICS[category]
    for index, token in enumerate(words):
        if any(token.startswith(topic) for topic in topics):
            window = words[max(0, index - _NEGATION_WINDOW) : index]
            if any(cue in _NEGATION_CUES for cue in window):
                return True
    return False
