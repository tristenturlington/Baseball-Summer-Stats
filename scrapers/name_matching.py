"""
Site stat pages often display a player's name differently than however
it's listed in your roster CSV -- confirmed example: Dom Longo shows up
as "Dominic Longo II" on the real Draft League site. Exact string
matching fails on suffixes (Jr., Sr., II, III), nicknames (Dom vs
Dominic, Jax vs Jackson), and punctuation differences.

This does a best-effort fuzzy match: strip suffixes/punctuation, then
match on last name, falling back to first-initial + last-name if there
are multiple candidates with the same last name on the page.
"""

import re

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def _clean_tokens(name: str) -> list[str]:
    name = re.sub(r"[.,']", "", name.lower())
    tokens = name.split()
    return [t for t in tokens if t not in SUFFIXES]


def find_best_match(roster_name: str, site_names: list[str]) -> str | None:
    """Returns the site_names entry that best matches roster_name, or
    None if nothing reasonable is found."""
    roster_tokens = _clean_tokens(roster_name)
    if not roster_tokens:
        return None
    roster_last = roster_tokens[-1]
    roster_first_initial = roster_tokens[0][0] if roster_tokens[0] else ""

    # Pass 1: exact match after cleaning (handles suffix-only differences)
    for site_name in site_names:
        if _clean_tokens(site_name) == roster_tokens:
            return site_name

    # Pass 2: same last name AND same first-initial (handles Dom vs Dominic,
    # Jax vs Jackson -- nicknames that share a first initial)
    candidates = []
    for site_name in site_names:
        site_tokens = _clean_tokens(site_name)
        if not site_tokens:
            continue
        if site_tokens[-1] == roster_last and site_tokens[0][:1] == roster_first_initial:
            candidates.append(site_name)
    if len(candidates) == 1:
        return candidates[0]

    # Pass 3: last name only, if it's unique on the page
    last_name_only = [s for s in site_names if _clean_tokens(s) and _clean_tokens(s)[-1] == roster_last]
    if len(last_name_only) == 1:
        return last_name_only[0]

    return None
