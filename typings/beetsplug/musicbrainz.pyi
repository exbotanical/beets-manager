# Mirrors beets 2.14.1 beetsplug/musicbrainz.py for what beets-manager uses; the
# plugin's API helper is typed by typings/beetsplug/_utils/musicbrainz.pyi.

from beets.metadata_plugins import IDResponse, SearchApiMetadataSourcePlugin
from beetsplug._utils.musicbrainz import MusicBrainzAPI

class MusicBrainzPlugin(SearchApiMetadataSourcePlugin[IDResponse]):
    @property
    def mb_api(self) -> MusicBrainzAPI: ...
