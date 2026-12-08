from types import MappingProxyType
from typing import TYPE_CHECKING

from beets_manager.config.model import LinkKind
from beets_manager.sharing.hardlinks import HardlinkTree
from beets_manager.sharing.record import LinkRecord
from beets_manager.sharing.symlinks import SymlinkTree

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from beets_manager.config.model import ShareTarget
    from beets_manager.sharing.links import LinkTree

# Builds the tree of a share root for a library directory and a link record file.
type LinkTreeFactory = Callable[[Path, Path, Path], LinkTree]

LINK_TREES: Mapping[LinkKind, LinkTreeFactory] = MappingProxyType(
    {
        LinkKind.SYMLINK: lambda root, _library, _record: SymlinkTree(root),
        LinkKind.HARDLINK: lambda root, library, record: HardlinkTree(
            root, library, LinkRecord(record)
        ),
    }
)


def link_tree(target: ShareTarget, library: Path, record: Path) -> LinkTree:
    """Return the tree of ``target``; only a hardlink tree reads ``record``."""
    return LINK_TREES[target.links](target.root, library, record)
