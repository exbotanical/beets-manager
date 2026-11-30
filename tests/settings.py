from typing import TYPE_CHECKING

from beets_manager.config.loader import load_settings

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.config.model import Settings


def write_config(directory: Path, *lines: str) -> Path:
    """Writes a config.toml that places every configured path in ``directory``."""
    config = directory / "config.toml"
    paths = [
        f'paths.legacy_check_cache = "{directory / "check.tsv"}"',
        f'paths.share = "{directory / "share"}"',
        f'paths.replaced = "{directory / "replaced"}"',
        f'paths.replaced_log = "{directory / "replaced.log"}"',
    ]
    _ = config.write_text("\n".join([*paths, *lines]))
    return config


def isolated_settings(directory: Path, *lines: str) -> Settings:
    return load_settings(write_config(directory, *lines))
