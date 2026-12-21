from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.share.rules import QueryRule
from beets_manager.common.errors import RuleError
from beets_manager.core.library.selectors import QueryWords

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ('albumartist:"Nurse With Wound"', ("albumartist:Nurse With Wound",)),
        ("albumartist:Godz album::^Contact", ("albumartist:Godz", "album::^Contact")),
        ("label:'A B' , label:C", ("label:A B", ",", "label:C")),
        ('albumartist:"Guns N\' Roses"', ("albumartist:Guns N' Roses",)),
    ],
)
def test_words(beets_env: BeetsEnv, line: str, words: tuple[str, ...]) -> None:
    assert QueryRule(query=line).selector(beets_env.open()) == QueryWords(words)


@pytest.mark.parametrize(
    "line",
    [
        "albumartist:Guns N' Roses",
        'album:"Hopes and Fears',
        "   ",
        'albumartist: "Amos & Sara"',
        "album:: year:1970",
        "album::(",
    ],
)
def test_rejects(beets_env: BeetsEnv, line: str) -> None:
    with pytest.raises(RuleError):
        _ = QueryRule(query=line).selector(beets_env.open())
