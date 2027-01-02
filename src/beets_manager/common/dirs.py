from dataclasses import dataclass
from typing import TYPE_CHECKING

from music_manager_runtime.dirs import AppDirs

if TYPE_CHECKING:
    from pathlib import Path

APP_NAME = "beets-manager"


@dataclass(frozen=True, slots=True)
class BeetsManagerDirs(AppDirs):
    @property
    def config_file(self) -> Path:
        return self.config / "config.toml"

    @property
    def cache_db(self) -> Path:
        return self.cache / "checks.sqlite3"

    @property
    def log_file(self) -> Path:
        return self.log / f"{APP_NAME}.log"

    @property
    def lock_file(self) -> Path:
        return self.state / "mutate.lock"

    @property
    def check_results(self) -> Path:
        return self.cache / "plans" / "checks"

    @property
    def lookup_results(self) -> Path:
        return self.cache / "plans" / "lookups"

    @property
    def sheets(self) -> Path:
        return self.state / "import"

    @property
    def manual_releases(self) -> Path:
        return self.state / "manual"

    @property
    def journals(self) -> Path:
        return self.state / "journal"

    @property
    def themes(self) -> Path:
        return self.config / "themes"

    @property
    def appearance_selection(self) -> Path:
        return self.state / "appearance.toml"

    def share_rules(self, target: str) -> Path:
        return self.data / "share" / f"{target}.toml"

    def share_links(self, target: str) -> Path:
        return self.data / "share" / f"{target}.links"
