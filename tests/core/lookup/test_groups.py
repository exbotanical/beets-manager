import pytest

from beets_manager.core.lookup.groups import Version, alternatives, candidate_ids, sided


def _versions(*formats: tuple[str, ...]) -> tuple[Version, ...]:
    return tuple(Version(f"r{index}", media) for index, media in enumerate(formats))


@pytest.mark.parametrize(
    ("formats", "expected"),
    [
        ((('12" Vinyl',), ("Cassette",), ("Shellac",)), True),
        ((("Vinyl", "Box Set"),), True),
        ((('7" Flexi-disc',), ("8-Track Cartridge",)), True),
        ((("Vinyl",), ("CD",)), False),
        ((("Vinyl", "CD"),), False),
        ((("Vinyl",), ("File",)), False),
        ((("Vinyl",), ("",)), False),
        ((("Box Set",),), False),
        ((), False),
    ],
    ids=[
        "every-release-sided",
        "container-ignored",
        "sized-and-cartridge",
        "a-cd-release",
        "a-release-with-a-cd",
        "a-digital-release",
        "a-release-of-unknown-format",
        "only-a-container",
        "no-releases",
    ],
)
def test_a_group_is_sided_only_when_every_release_has_sides(
    formats: tuple[tuple[str, ...], ...], *, expected: bool
) -> None:
    assert sided(_versions(*formats)) is expected


@pytest.mark.parametrize(
    ("formats", "limit", "expected"),
    [
        (
            (("Vinyl",), ("CD",), ("Digital Media",), ("Cassette",)),
            4,
            ("r2", "r1", "r0", "r3"),
        ),
        ((("Vinyl",), ("CD", "Vinyl"), ("File", "CD")), 2, ("r2", "r1")),
        ((("CD",), ("SACD",), ("File",)), 2, ("r2", "r0")),
        ((("Vinyl",),), 3, ("r0",)),
    ],
    ids=[
        "digital-unsided-sided",
        "mixed-media",
        "limit-in-source-order",
        "fewer-than-limit",
    ],
)
def test_candidates_put_digital_releases_first_and_sided_releases_last(
    formats: tuple[tuple[str, ...], ...], limit: int, expected: tuple[str, ...]
) -> None:
    assert candidate_ids(_versions(*formats), limit) == expected


def test_alternatives_are_the_other_releases_without_sides() -> None:
    versions = _versions(("CD",), ("Vinyl",), ("File",), ("CD",))
    assert alternatives(versions, "r3", 5) == ("r2", "r0")
