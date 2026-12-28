"""Select subject names and key details for publisher supplements."""

from .model import clean, term_key

MAX_TERMS = 48


def keywords(audit, terms):
    if len(terms) > MAX_TERMS or any(not clean(t) or len(t) > 120 for t in terms):
        raise ValueError("supply up to 48 publisher terms of 1–120 characters")
    supplied = [clean(t) for t in terms]
    # Give requested names and details priority over automatic expansions.
    primary = [q["text"] for q in audit["terms"] if q.get("origin") == "user"]
    defaults = primary + [item["text"] for item in audit["details"] + audit["terms"]]
    by_key = {}
    for term in supplied or defaults:
        by_key.setdefault(term_key(term), term)
    values = list(by_key.values())
    return values[:MAX_TERMS], max(0, len(values) - MAX_TERMS)
