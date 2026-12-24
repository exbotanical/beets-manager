import re

PREFIX_HEADER = "x-forwarded-prefix"
MAX_PREFIX_LENGTH = 256
# One or more path segments of unreserved characters, none of them "." or "..".
_PREFIX = re.compile(r"(?:/(?!\.{1,2}(?:/|\Z))[A-Za-z0-9._~-]+)+")
_BASE = re.compile(r"<base\b[^>]*>")


def forwarded_prefix(header: str | None) -> str:
    """Return the path prefix that ``header`` names, or "" when it names none.

    A prefix is at most ``MAX_PREFIX_LENGTH`` characters of path segments, each a
    slash and unreserved URL characters, without a trailing slash.
    """
    if (
        header is None
        or len(header) > MAX_PREFIX_LENGTH
        or _PREFIX.fullmatch(header) is None
    ):
        return ""
    return header


def with_base(page: str, prefix: str) -> str:
    """Return ``page`` with its base element replaced by one at ``prefix``."""
    return _BASE.sub(f'<base href="{prefix}/" />', page, count=1)
