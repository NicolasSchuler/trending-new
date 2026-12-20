"""Text and symbols shared by terminal listings and the interactive picker."""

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


def display_name(developer: Entry) -> str:
    """Return a developer's display name, or nothing when it merely repeats the login.

    Earlier releases stored the login in its place.
    """
    repeats_login = developer.description.casefold() == developer.identifier.casefold()
    return "" if repeats_login else developer.description
