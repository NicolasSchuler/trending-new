"""The error type that is reported to the user without a traceback."""


class TrendingError(Exception):
    """A failure the user can act on.

    The command line prints the message on one line and exits with status 1. Raise it for
    expected problems such as an unreachable network, an unusable state database, or a page
    GitHub no longer serves in the expected shape; let programming errors propagate.
    """
