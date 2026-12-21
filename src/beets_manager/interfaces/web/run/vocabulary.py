from typing import TYPE_CHECKING

from beets_manager.actions.import_.apply import values_in_use
from beets_manager.core.albums.vocabulary import Vocabulary, genre_key
from beets_manager.interfaces.web.models import GenreOption

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from beets_manager.core.config.model import Settings
    from beets_manager.core.library.backend import LibraryBackend


def picker_options(
    settings: Settings, library: LibraryBackend, added: Sequence[str]
) -> tuple[list[GenreOption], list[str]]:
    """Return the genres and the categories that the run's pickers offer.

    The genres are the known genres, the library's, and those added in the run,
    first spelling first by ``genre_key``, less the denied genres. A genre that
    names a category, or that equals a known category, carries that category.
    """
    names = settings.vocabulary
    vocabulary = Vocabulary.of(
        library.albums(), names.category_names, names.denied_genres
    )
    in_use = values_in_use(library, vocabulary)
    known_categories = {genre_key(c): c for c in reversed(names.known_categories)}
    genres = [
        genre
        for genre in _distinct(
            [*names.known_genres, *sorted(in_use.listed_genres), *added]
        )
        if not vocabulary.denies(genre)
    ]
    options = [
        GenreOption(
            name=genre,
            category=vocabulary.named_category(genre)
            or known_categories.get(genre_key(genre)),
        )
        for genre in genres
    ]
    categories = _distinct([*names.known_categories, *sorted(in_use.categories)])
    return options, categories


def _distinct(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    distinct: list[str] = []
    for value in values:
        key = genre_key(value)
        if key not in seen:
            seen.add(key)
            distinct.append(value)
    return distinct
