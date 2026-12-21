import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from beets_manager.core.library.records import AlbumRecord

# The words that Title Case leaves in lower case, except as the first word.
MINOR_WORDS = frozenset({"a", "and", "in", "of", "the"})
NONSPACING_MARK = "Mn"


def genre_key(name: str) -> str:
    """Return ``name`` without case, spaces, hyphens, "&", "and", or punctuation.

    A "/" stays, because it separates two genres.
    """
    spaced = name.casefold().replace("&", " and ")
    kept = "".join(c if c.isalnum() or c == "/" else " " for c in spaced)
    return "".join(word for word in kept.split() if word != "and")


def name_key(name: str) -> str:
    """Return the ``genre_key`` of the NFKC form of ``name``, or that form casefolded.

    The casefolded form stands for a name without a letter or a digit, such as
    "!!!", whose ``genre_key`` is empty.
    """
    normal = unicodedata.normalize("NFKC", name)
    return genre_key(normal) or normal.casefold()


def fold_genre(name: str) -> str:
    """Return ``name`` without letter case, accents, or repeated whitespace.

    The accents are the nonspacing marks of the NFKD form of ``name``.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    unaccented = "".join(
        char for char in decomposed if unicodedata.category(char) != NONSPACING_MARK
    )
    return " ".join(unaccented.casefold().split())


def denial_key(name: str) -> str:
    """Return the ``genre_key`` of the ``fold_genre`` of ``name``.

    Two genres match under it as under ``genre_key``, ignoring accents as well.
    """
    return genre_key(fold_genre(name))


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
    """The library's genres and categories, and the genres that no proposal has.

    Those are the genres that name a category and the denied genres. Each mapping
    is keyed by ``genre_key``.
    """

    # The spelling of each library genre on the most albums, of those not denied.
    spellings: Mapping[str, str]
    categories: Mapping[str, str]
    # The key of the category that each genre names.
    named: Mapping[str, str]
    albums: tuple[CategorizedAlbum, ...]
    # The ``denial_key`` of each denied genre.
    denied: frozenset[str]

    @classmethod
    def of(
        cls,
        albums: Iterable[AlbumRecord],
        category_names: Mapping[str, str],
        denied_genres: Iterable[str],
    ) -> Self:
        """Return the vocabulary of ``albums``.

        ``category_names`` maps each genre that names a category to that category;
        every library category also names itself. No proposal has a genre of
        ``denied_genres``, nor a library spelling of one.
        """
        listed = list(albums)
        denied = frozenset(map(denial_key, denied_genres))
        counts = Counter(genre for album in listed for genre in album.genres)
        spellings: dict[str, str] = {}
        for genre, _ in counts.most_common():
            if denial_key(genre) not in denied:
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
            denied=denied,
        )

    def denies(self, genre: str) -> bool:
        return denial_key(genre) in self.denied

    def spelling(self, genre: str) -> str:
        """Return the library's spelling of ``genre``, or ``genre`` in Title Case."""
        return self.spellings.get(genre_key(genre)) or title_case(genre)

    def names_category(self, genre: str) -> bool:
        return genre_key(genre) in self.named

    def named_category(self, genre: str) -> str:
        """Return the library category that ``genre`` names, or ""."""
        return self.categories.get(self.named.get(genre_key(genre), ""), "")
