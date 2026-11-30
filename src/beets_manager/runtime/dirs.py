from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

from platformdirs import PlatformDirs

if TYPE_CHECKING:
    from pathlib import Path

APP_NAME = "beets-manager"


@dataclass(frozen=True, slots=True)
class AppDirs:
    config: Path
    data: Path
    cache: Path
    state: Path
    log: Path

    @classmethod
    def from_platformdirs(cls) -> Self:
        dirs = PlatformDirs(APP_NAME, appauthor=False)
        return cls(
            config=dirs.user_config_path,
            data=dirs.user_data_path,
            cache=dirs.user_cache_path,
            state=dirs.user_state_path,
            log=dirs.user_log_path,
        )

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
    def plans(self) -> Path:
        return self.state / "plans"

    @property
    def journals(self) -> Path:
        return self.state / "journal"

    @property
    def share_rules(self) -> Path:
        return self.data / "share.toml"
