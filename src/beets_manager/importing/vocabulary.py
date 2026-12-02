from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from beets_manager.library.records import AlbumRecord

# The words that Title Case leaves in lower case, except as the first word.
MINOR_WORDS = frozenset({"a", "and", "in", "of", "the"})


def genre_key(name: str) -> str:
    """Return ``name`` without case, spaces, hyphens, "&", "and", or punctuation.

    A "/" stays, because it separates two genres.
    """
    spaced = name.casefold().replace("&", " and ")
    kept = "".join(c if c.isalnum() or c == "/" else " " for c in spaced)
    return "".join(word for word in kept.split() if word != "and")


def title_case(name: str) -> str:
    """Capitalise each word and each part after a hyphen; minor words stay lower case.

    The first word is capitalised even when it is a minor word, and the letters after
    the first of each part keep their case, so that "IDM" stays "IDM".
    """
    return " ".join(
        word.lower()
        if index and word.lower() in MINOR_WORDS
        else "-".join(part[:1].upper() + part[1:] for part in word.split("-"))
        for index, word in enumerate(name.split())
    )


@dataclass(frozen=True, slots=True)
class CategorizedAlbum:
    """The category of a library album and the ``genre_key`` of each of its genres."""

    category: str
    genres: frozenset[str]


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """The library's genres and categories, and the genres that name a category.

    Each mapping is keyed by ``genre_key``.
    """

    # The spelling of each library genre on the most albums.
    spellings: Mapping[str, str]
    categories: Mapping[str, str]
    # The key of the category that each genre names.
    named: Mapping[str, str]
    albums: tuple[CategorizedAlbum, ...]

    @classmethod
    def of(
        cls, albums: Iterable[AlbumRecord], category_names: Mapping[str, str]
    ) -> Self:
        """Return the vocabulary of ``albums``.

        ``category_names`` maps each genre that names a category to that category;
        every library category also names itself.
        """
        listed = list(albums)
        counts = Counter(genre for album in listed for genre in album.genres)
        spellings: dict[str, str] = {}
        for genre, _ in counts.most_common():
            _ = spellings.setdefault(genre_key(genre), genre)
        categories = {genre_key(album.category): album.category for album in listed}
        _ = categories.pop("", None)
        configured = {genre_key(g): genre_key(c) for g, c in category_names.items()}
        return cls(
            spellings=spellings,
            categories=categories,
            named={**{key: key for key in categories}, **configured},
            albums=tuple(
                CategorizedAlbum(
                    album.category, frozenset(map(genre_key, album.genres))
                )
                for album in listed
                if album.category
            ),
        )

    def spelling(self, genre: str) -> str:
        """Return the library's spelling of ``genre``, or ``genre`` in Title Case."""
        return self.spellings.get(genre_key(genre)) or title_case(genre)

    def names_category(self, genre: str) -> bool:
        return genre_key(genre) in self.named

    def named_category(self, genre: str) -> str:
        """Return the library category that ``genre`` names, or ""."""
        return self.categories.get(self.named.get(genre_key(genre), ""), "")
