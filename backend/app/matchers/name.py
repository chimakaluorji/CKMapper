"""Name matcher: how similar the identifiers look (fuzzy text, initials and abbreviations)."""
from rapidfuzz import fuzz

from app.matchers.base import ColumnInfo, words

NAME = "name"


def _is_subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(ch in it for ch in short)


def abbreviation_score(source: list[str], target: list[str]) -> float:
    """Detect cryptic names: 'bd' = initials of birth_date, 'gndr' / 'dt' = letters of gender / date."""
    s, t = "".join(source), "".join(target)
    if not s or not t or s == t:
        return 0.0
    if len(source) == 1 and s == "".join(w[0] for w in target) and len(target) > 1:
        return 0.85  # initials
    if len(source) == 1 and len(s) >= 2 and len(s) < len(t) and s[0] == t[0] and _is_subsequence(s, t):
        return 0.60 + 0.25 * (len(s) / len(t))  # dropped vowels / truncation
    # source tokens abbreviate target tokens one-to-one, e.g. 'pt_no' vs 'person_id' handled by fuzzy only
    return 0.0


def name_score(source: ColumnInfo, target: ColumnInfo) -> float:
    sw, tw = words(source.name), words(target.name)
    s, t = " ".join(sw), " ".join(tw)
    if not s or not t:
        return 0.0
    if s == t:
        return 1.0
    fuzzy = max(fuzz.token_sort_ratio(s, t), fuzz.token_set_ratio(s, t), fuzz.ratio(s, t)) / 100
    # an identical word inside a longer name is weaker evidence than a full match
    fuzzy *= 0.9
    # abbreviations can also hide in the other direction (rare), so test both
    abbr = max(abbreviation_score(sw, tw), abbreviation_score(tw, sw))
    return round(min(1.0, max(fuzzy, abbr)), 4)


class NameMatcher:
    name = NAME

    def score(self, target: ColumnInfo, sources: list[ColumnInfo]) -> list[float]:
        return [name_score(src, target) for src in sources]
