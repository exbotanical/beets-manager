# Mirrors beets 2.14.1 beetsplug/discogs/__init__.py for what beets-manager uses;
# discogs_client has no annotations, so the plugin's client and its errors are of
# unknown type.

from beets.metadata_plugins import IDResponse, SearchApiMetadataSourcePlugin
from discogs_client import Client

CONNECTION_ERRORS: tuple[type[Exception], ...]

class DiscogsPlugin(SearchApiMetadataSourcePlugin[IDResponse]):
    discogs_client: Client
