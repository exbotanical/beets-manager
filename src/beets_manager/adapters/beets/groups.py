from typing import TYPE_CHECKING

import requests
from beets import metadata_plugins
from beetsplug.discogs import CONNECTION_ERRORS, DiscogsPlugin
from beetsplug.musicbrainz import MusicBrainzPlugin
from discogs_client import Master

from beets_manager.core.library.backend import (
    GroupUnlisted,
    NoReleaseGroups,
    SourceFailure,
)
from beets_manager.core.lookup.groups import Version

if TYPE_CHECKING:
    from beets_manager.core.lookup.sources import MetadataSource

# The most releases that one page of a MusicBrainz browse request returns.
MUSICBRAINZ_PAGE = 100
DISCOGS_PAGE = 100


class BeetsReleaseGroups:
    """A ``ReleaseGroups`` that lists releases through beets' source plugins.

    Each group is listed once per run: a Discogs master by its versions, a
    MusicBrainz release group by browsing its releases with their media.
    """

    def __init__(self) -> None:
        self._listed: dict[tuple[str, str], tuple[Version, ...] | SourceFailure] = {}

    def versions(
        self, source: MetadataSource, group_id: str
    ) -> tuple[Version, ...] | SourceFailure:
        key = (source.label, group_id)
        if key not in self._listed:
            self._listed[key] = _list(source, group_id)
        return self._listed[key]


def _list(source: MetadataSource, group_id: str) -> tuple[Version, ...] | SourceFailure:
    plugin = metadata_plugins.get_metadata_source(source.label)
    try:
        if isinstance(plugin, DiscogsPlugin):
            return _discogs_versions(plugin, group_id)
        if isinstance(plugin, MusicBrainzPlugin):
            return _musicbrainz_versions(plugin, group_id)
    except (*CONNECTION_ERRORS, requests.RequestException) as error:
        unlisted = GroupUnlisted(
            source=source.label, group_id=group_id, error=str(error)
        )
        return SourceFailure(problem=unlisted)
    return SourceFailure(problem=NoReleaseGroups(source=source.label))


def _discogs_versions(plugin: DiscogsPlugin, master_id: str) -> tuple[Version, ...]:
    versions = Master(plugin.discogs_client, {"id": int(master_id)}).versions
    versions.per_page = DISCOGS_PAGE
    return tuple(
        Version(str(release.data["id"]), tuple(release.data.get("major_formats", ())))
        for release in versions
    )


def _musicbrainz_versions(
    plugin: MusicBrainzPlugin, group_id: str
) -> tuple[Version, ...]:
    api = plugin.mb_api
    versions: list[Version] = []
    while True:
        page = api.get_json(
            f"{api.api_root}/release",
            params={
                "release-group": group_id,
                "inc": "media",
                "limit": MUSICBRAINZ_PAGE,
                "offset": len(versions),
            },
        )
        releases = page.get("releases", [])
        versions.extend(
            Version(
                release["id"],
                tuple(medium.get("format") or "" for medium in release["media"]),
            )
            for release in releases
        )
        # A page holds at most 500 tracks, so it can hold fewer releases than the
        # limit; the next page starts after the releases received, and an empty
        # page ends the group.
        total = page.get("release_count")
        if not releases or (total is not None and len(versions) >= total):
            return tuple(versions)
