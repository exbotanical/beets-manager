from typing import TYPE_CHECKING

from beets_manager.actions.share.rules import ArtistRule, QueryRule
from tests.actions.share.scenario import Scenario, overriding

if TYPE_CHECKING:
    from pathlib import Path


def test_include_minus_exclude(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    service = scenario.service()
    rules = [
        ArtistRule(artist="Nurse With Wound"),
        QueryRule(query="albumartist:Godz album::^Contact"),
        QueryRule(query="album::(?i)live", exclude=True),
    ]
    report = service.apply(service.plan(rules), overriding())
    assert (scenario.shared(), report.shared, report.changes) == (
        ["Nurse With Wound/Chance (1979)", "The Godz/Contact High (1966)"],
        2,
        2,
    )
