from typing import TYPE_CHECKING

from music_manager_runtime.scan import PathPatterns

from beets_manager.sharing.rules import ArtistRule, QueryRule
from tests.sharing.scenario import Scenario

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
    report = service.apply(service.plan(rules), PathPatterns(()))
    assert (scenario.links(), report.shared, report.changes) == (
        {
            "Nurse With Wound/Chance (1979)": str(scenario.album(1)),
            "The Godz/Contact High (1966)": str(scenario.album(3)),
        },
        2,
        2,
    )
