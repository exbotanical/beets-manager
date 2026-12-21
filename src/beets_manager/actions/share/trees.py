from types import MappingProxyType
from typing import TYPE_CHECKING

from beets_manager.actions.share.hardlinks import HardlinkTree
from beets_manager.actions.share.record import LinkRecord
from beets_manager.actions.share.symlinks import SymlinkTree
from beets_manager.core.config.model import LinkKind

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from beets_manager.actions.share.links import LinkTree
    from beets_manager.core.config.model import ShareTarget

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
