from music_manager_runtime.config import FrozenModel

from beets_manager.common.stored_paths import StoredPath


class ItemRecord(FrozenModel):
    id: int
    album_id: int | None
    path: StoredPath
    title: str
    disc: int
    track: int
    # beets' name of the file format, such as FLAC or AAC; empty when unknown.
    format: str


class AlbumRecord(FrozenModel):
    id: int
    albumartist: str
    album: str
    year: int
    mb_albumid: str
    manual_id: str
    # 0 when unset.
    discogs_albumid: int
    # The folder of the album's first item; None for an album without items.
    path: StoredPath | None
    artpath: StoredPath | None
    genres: tuple[str, ...]
    category: str
    missing: int
    missing_note: str
    # The lines of the check_overrides field, one per accepted check failure.
    check_overrides: str

    @property
    def release_ids(self) -> frozenset[str]:
        """Return the release IDs that the album's ID fields store."""
        discogs = str(self.discogs_albumid) if self.discogs_albumid else ""
        return frozenset(i for i in (self.mb_albumid, self.manual_id, discogs) if i)
