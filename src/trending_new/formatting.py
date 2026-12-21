"""Text and symbols shared by terminal listings, messages, and the interactive picker."""

from collections.abc import Sequence

from trending_new.models import Entry

STARS_GLYPH = "★"
GAIN_GLYPH = "↑"
RANGE_SUFFIXES = {"daily": "day", "weekly": "wk", "monthly": "mo"}
PICK_TAG = "pick"
"""Stands where the gain would be for a curated pick, which has no gain."""
_THOUSAND = 1_000


def format_count(value: int) -> str:
    """Format a count compactly, e.g. 950, 1.5k, 2k, or 3.1m.

    Args:
        value: The count.

    Returns:
        The plain number below 1,000; otherwise the value rounded to one decimal with a k,
        m, or b suffix. Values that round up to a full thousand move to the next suffix.
    """
    if value < _THOUSAND:
        return str(value)
    for divisor, suffix in ((1_000, "k"), (1_000_000, "m")):
        scaled = round(value / divisor, 1)
        if scaled < _THOUSAND:
            return f"{scaled:g}{suffix}"
    return f"{round(value / 1_000_000_000, 1):g}b"


def join_words(words: Sequence[str], conjunction: str, *, most: int | None = None) -> str:
    """Join words as English does: "a", "a or b", or "a, b, or c".

    Args:
        words: The words to join.
        conjunction: What stands before the last one.
        most: How many to name before counting the rest, as in "a, b, and 7 more". A single
            word more than that is named too, because counting it would not be shorter.
    """
    if most is not None and len(words) > most + 1:
        words = [*words[:most], f"{len(words) - most} more"]
    if len(words) <= 2:  # noqa: PLR2004 - two words need no comma
        return f" {conjunction} ".join(words)
    return f"{', '.join(words[:-1])}, {conjunction} {words[-1]}"


def display_name(developer: Entry) -> str:
    """Return a developer's display name, or nothing when it merely repeats the login.

    Earlier releases stored the login in its place.
    """
    repeats_login = developer.description.casefold() == developer.identifier.casefold()
    return "" if repeats_login else developer.description
