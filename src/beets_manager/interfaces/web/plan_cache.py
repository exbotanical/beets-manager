import hashlib
import threading
from typing import TYPE_CHECKING

from beets_manager.workflows.library import result_stores
from beets_manager.workflows.plan import cached_plans

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.core.plan.plan import Plan, Skipped
    from beets_manager.core.plan.store import ResultStore
    from beets_manager.core.releases.release import Release
    from beets_manager.workflows.context import AppContext


class PlanCache:
    """Each release's plan from the result stores, read again only once it changed.

    A release's plan is read again when its files, the files of its stored results,
    or the settings are not what they were when it was last read.
    """

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._plans: dict[Path, tuple[str, Plan | Skipped]] = {}

    def plans(
        self, context: AppContext, releases: Sequence[Release]
    ) -> list[Plan | Skipped]:
        """Return each release's plan from the cache, in order; nothing runs.

        The cache keeps the plans of ``releases`` alone.
        """
        stores = tuple(result_stores(context).values())
        settings = hashlib.sha256(
            context.settings.model_dump_json().encode()
        ).hexdigest()
        keys = {release.path: _key(release, stores, settings) for release in releases}
        with self._lock:
            known = dict(self._plans)
        changed = [r for r in releases if known.get(r.path, ("",))[0] != keys[r.path]]
        if changed:
            _, plans = cached_plans(context, changed)
            for release, plan in zip(changed, plans, strict=True):
                known[release.path] = (keys[release.path], plan)
        with self._lock:
            self._plans = {path: known[path] for path in keys}
        return [known[release.path][1] for release in releases]


def _key(release: Release, stores: Sequence[ResultStore], settings: str) -> str:
    """Return what a release's plan is read from: its files, its stores' files."""
    parts = [release.fingerprint(), settings]
    for store in stores:
        try:
            stat = store.path(release.path).stat()
        except FileNotFoundError:
            parts.append("none")
        else:
            parts.append(f"{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}")
    return "\n".join(parts)
