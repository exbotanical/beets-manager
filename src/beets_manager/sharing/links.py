import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.runtime.errors import ShareError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.actions import Action


def link_name(album: Path, library: Path, archive_subfolder: str) -> Path:
    """Return the album's path in the library, without a leading archive subfolder."""
    if not album.is_relative_to(library) or album == library:
        message = f"album outside the library: {album}"
        raise ShareError(message)
    parts = album.relative_to(library).parts
    if parts[0] == archive_subfolder and len(parts) > 1:
        parts = parts[1:]
    return Path(*parts)


@dataclass(frozen=True, slots=True)
class RemoveLink:
    root: Path
    name: Path

    def describe(self) -> str:
        return f"- {self.name}"

    def perform(self) -> None:
        link = self.root / self.name
        link.unlink()
        # The share mirrors Artist/Album, so a folder that held only this link goes.
        folder = link.parent
        while folder != self.root and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent


@dataclass(frozen=True, slots=True)
class CreateLink:
    root: Path
    name: Path
    target: Path

    def describe(self) -> str:
        return f"+ {self.name}"

    def perform(self) -> None:
        link = self.root / self.name
        link.parent.mkdir(parents=True, exist_ok=True)
        # A link created under a temporary name replaces any old link in one step.
        temporary = link.with_name(f".{link.name}.{uuid.uuid4().hex}")
        temporary.symlink_to(self.target)
        try:
            _ = temporary.replace(link)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise


class LinkTree:
    """The share: symlinks to album folders, beside regular files it never touches."""

    def __init__(self, root: Path) -> None:
        self.root: Path = root

    def links(self) -> dict[Path, Path]:
        found: dict[Path, Path] = {}
        for folder, dirnames, filenames in os.walk(self.root):
            for name in (*dirnames, *filenames):
                path = Path(folder, name)
                if path.is_symlink():
                    found[path.relative_to(self.root)] = path.readlink()
        return found

    def reconcile(self, wanted: Mapping[Path, Path]) -> list[Action]:
        existing = self.links()
        if blocked := sorted(
            name
            for name in wanted
            if name not in existing and (self.root / name).exists()
        ):
            message = f"not a link, so left as it is: {self.root / blocked[0]}"
            raise ShareError(message)
        # As soulseek_share does, a link whose target changed is removed, then added.
        removals: list[Action] = [
            RemoveLink(self.root, name)
            for name, target in sorted(existing.items())
            if wanted.get(name) != target
        ]
        additions: list[Action] = [
            CreateLink(self.root, name, target)
            for name, target in sorted(wanted.items())
            if existing.get(name) != target
        ]
        return [*removals, *additions]
