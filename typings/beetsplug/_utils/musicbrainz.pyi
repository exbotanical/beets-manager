# Mirrors beets 2.14.1 beetsplug/_utils/musicbrainz.py for what beets-manager uses;
# get_json takes *args and **kwargs (beetsplug/_utils/musicbrainz.py:628), which
# type checkers read as arguments of unknown type.

from collections.abc import Mapping
from typing import Any

class MusicBrainzAPI:
    api_root: str
    def get_json(self, url: str, params: Mapping[str, str | int]) -> dict[str, Any]: ...
