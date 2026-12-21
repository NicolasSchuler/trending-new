"""The error types that are reported to the user without a traceback."""


class TrendingError(Exception):
    """A failure the user can act on.

    The command line prints the message on one line and exits with status 1. Raise it for
    expected problems such as an unusable state database or a language that does not exist;
    let programming errors propagate.
    """


class PageError(TrendingError):
    """One upstream page that could not be fetched or read.

    The other pages of a check may still be fine, so the check goes on without this one and
    names it at the end. A problem with the request itself, such as a language that does not
    exist, is a plain `TrendingError` and ends the check.

    Attributes:
        reason: What went wrong, as a clause that can follow a colon.
        advice: What the user can do about it, as one or more sentences, or an empty string.
        site_is_down: Whether the other pages of the same site would fail the same way.
    """

    def __init__(self, reason: str, advice: str = "", *, site_is_down: bool = False) -> None:
        """Keep the parts, so that a message can name the page in front of them."""
        super().__init__(f"{reason}. {advice}".rstrip())
        self.reason = reason
        self.advice = advice
        self.site_is_down = site_is_down
