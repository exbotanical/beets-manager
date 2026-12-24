import pytest

from beets_manager.interfaces.web.queue.batch import describe, merged
from beets_manager.interfaces.web.queue.commands import (
    Batch,
    CheckOverride,
    ChoiceChange,
)
from beets_manager.interfaces.web.queue.entries import Choice

CHOICE = Choice("Jazz", ("Hip Hop", "Zeuhl"), replace=False)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            ChoiceChange(add_genres=("Hip-Hop", "Krautrock", "krautrock")),
            Choice("Jazz", ("Hip Hop", "Zeuhl", "Krautrock"), replace=False),
        ),
        (
            ChoiceChange(remove_genres=("hip-hop",)),
            Choice("Jazz", ("Zeuhl",), replace=False),
        ),
        (
            ChoiceChange(remove_genres=("Zeuhl",), add_genres=("Zeuhl",)),
            Choice("Jazz", ("Hip Hop", "Zeuhl"), replace=False),
        ),
        (ChoiceChange(), CHOICE),
        (
            ChoiceChange(category="Electronic", replace=True),
            Choice("Electronic", ("Hip Hop", "Zeuhl"), replace=True),
        ),
        (
            ChoiceChange(add_genres=("Krautrock", "Ambient")),
            Choice("Jazz", ("Hip Hop", "Zeuhl", "Krautrock", "Ambient"), replace=False),
        ),
    ],
    ids=[
        "add-by-genre-key",
        "remove-keeps-others",
        "remove-then-add",
        "none",
        "fields",
        "added-in-order",
    ],
)
def test_a_merged_choice_changes_only_what_the_change_sets(
    change: ChoiceChange, expected: Choice
) -> None:
    assert merged(CHOICE, change) == expected


@pytest.mark.parametrize(
    ("batch", "description"),
    [
        (
            Batch(("a", "b"), (), ChoiceChange(category="Jazz", add_genres=("Zeuhl",))),
            "set category Jazz; add Zeuhl on 2 releases",
        ),
        (
            Batch(
                (),
                (
                    CheckOverride(
                        "decode", enabled=True, justification="x", jobs=("a",)
                    ),
                ),
                ChoiceChange(),
            ),
            "override decode on 1 release",
        ),
        (
            Batch(("a", "b", "c"), (), ChoiceChange(replace=False)),
            "do not replace on 3 releases",
        ),
        (
            Batch(
                ("a", "b", "c"),
                (
                    CheckOverride(
                        "decode", enabled=True, justification="x", jobs=("d",)
                    ),
                    CheckOverride(
                        "flac", enabled=False, justification="", jobs=("d", "e")
                    ),
                ),
                ChoiceChange(category="Folk"),
            ),
            (
                "set category Folk on 3 releases; override decode on 1 release;"
                " stop overriding flac on 2 releases"
            ),
        ),
    ],
    ids=["category-and-genre", "override", "replace", "choice-and-overrides"],
)
def test_a_batch_is_described_by_what_it_changes(
    batch: Batch, description: str
) -> None:
    assert describe(batch) == description


def test_a_batch_changes_each_job_of_its_choice_and_its_overrides_once() -> None:
    override = CheckOverride("decode", enabled=True, justification="x", jobs=("b", "c"))
    assert Batch(("a", "b"), (override,), ChoiceChange()).jobs == ("a", "b", "c")
