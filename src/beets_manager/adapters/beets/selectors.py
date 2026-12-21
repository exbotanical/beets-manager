import os
import re
import shlex

from beets.dbcore.query import AndQuery, MatchQuery, PathQuery, Query
from beets.library import Album

from beets_manager.common.errors import LibraryError, RuleError
from beets_manager.core.library.selectors import (
    AllOf,
    FieldEquals,
    ItemsUnder,
    QueryWords,
    Selector,
)

# beets reads a term that names a field without a value as a match of every album.
FIELD_WITHOUT_VALUE = re.compile(r"[^:]+::?")


def beets_query(selector: Selector | None) -> Query | list[str] | None:
    # Library.albums parses query words itself; its parser has no complete type.
    match selector:
        case None:
            return None
        case QueryWords(words=words):
            return list(words)
        case _:
            return compile_selector(selector)


def compile_selector(selector: Selector) -> Query:
    match selector:
        case FieldEquals(field=field, value=value):
            return Album.field_query(field, value, MatchQuery)
        case AllOf(parts=parts):
            return AndQuery([compile_selector(part) for part in parts])
        case ItemsUnder(path=path):
            return PathQuery("path", os.fsencode(path))
        case QueryWords():
            message = "query words select albums only on their own"
            raise LibraryError(message)


def split_query(text: str) -> tuple[str, ...]:
    """Split ``text`` as a shell splits words, rejecting what selects every album."""
    try:
        words = tuple(shlex.split(text))
    except ValueError:
        message = f"unmatched quote: {text}"
        raise RuleError(message) from None
    if not words:
        message = f"no terms: {text!r}"
        raise RuleError(message)
    if any(FIELD_WITHOUT_VALUE.fullmatch(word) for word in words):
        message = f"a field without a value: {text}"
        raise RuleError(message)
    return words
