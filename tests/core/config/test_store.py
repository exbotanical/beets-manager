import threading
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import ConfigError

from beets_manager.core.config.store import SettingEdit, SettingsStore

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """# Settings that replace the defaults.
[check]
  # The share of cutoffs that passes.
  transcode_max_share = 0.15

# The genres that import never proposes.
[vocabulary]
  denied_genres = ['Electronica']
"""


def _store(tmp_path: Path, text: str = CONFIG) -> SettingsStore:
    path = tmp_path / "config.toml"
    _ = path.write_text(text, encoding="utf-8")
    return SettingsStore(path)


def test_an_edit_keeps_the_comments_and_indentation_of_the_file(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    before, after = store.edit([SettingEdit(("check", "transcode_max_share"), 0.2)])
    assert (
        store.path.read_text(encoding="utf-8"),
        before.check.transcode_max_share,
        after.check.transcode_max_share,
    ) == (CONFIG.replace("0.15", "0.2"), 0.15, 0.2)


def test_an_edit_through_a_symlink_writes_its_target_and_keeps_the_link(
    tmp_path: Path,
) -> None:
    target = _store(tmp_path).path
    link = tmp_path / "link" / "config.toml"
    link.parent.mkdir()
    link.symlink_to(target)
    _ = SettingsStore(link).edit([SettingEdit(("web", "port"), 9000)])
    assert (link.is_symlink(), "port = 9000" in target.read_text(encoding="utf-8")) == (
        True,
        True,
    )


@pytest.mark.parametrize(
    "edit",
    [
        SettingEdit(("check", "transcode_max_share"), 2),
        SettingEdit(("check", "unknown"), 1),
        SettingEdit(("check", "transcode_max_share", "deeper"), 1),
    ],
    ids=["out-of-range", "unknown-key", "value-as-table"],
)
def test_an_invalid_edit_raises_and_leaves_the_file_unchanged(
    tmp_path: Path, edit: SettingEdit
) -> None:
    store = _store(tmp_path)
    with pytest.raises(ConfigError):
        _ = store.edit([edit])
    assert store.path.read_text(encoding="utf-8") == CONFIG


# [share] is written in two parts, which [check] separates.
SPLIT = """[share.targets.soulseek]
  links = "symlink"

[check]
  transcode_max_share = 0.15

[share.targets.m21]
  links = "hardlink"
  root = "/srv/m21"
"""


@pytest.mark.parametrize(
    "edit",
    [
        SettingEdit(("share", "targets", "x", "root"), "/x"),
        SettingEdit(("share", "targets", "m21"), None),
    ],
    ids=["set", "remove"],
)
def test_a_table_written_in_parts_is_refused_and_the_file_kept(
    tmp_path: Path, edit: SettingEdit
) -> None:
    store = _store(tmp_path, SPLIT)
    with pytest.raises(ConfigError):
        _ = store.edit([edit])
    assert store.path.read_text(encoding="utf-8") == SPLIT


def test_removing_a_key_restores_its_default(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _, after = store.edit([SettingEdit(("check", "transcode_max_share"), None)])
    assert (
        after.check.transcode_max_share,
        "transcode_max_share" in store.path.read_text(encoding="utf-8"),
    ) == (0.10, False)


def test_an_edit_of_a_nested_path_creates_its_tables(tmp_path: Path) -> None:
    store = _store(tmp_path)
    edits = [
        SettingEdit(("share", "targets", "m21", "links"), "hardlink"),
        SettingEdit(("share", "targets", "m21", "root"), str(tmp_path / "m21")),
    ]
    _, after = store.edit(edits)
    text = store.path.read_text(encoding="utf-8")
    assert (after.share.targets["m21"].root, "[share.targets.m21]" in text) == (
        tmp_path / "m21",
        True,
    )


def test_an_edit_of_an_absent_file_creates_it(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "new" / "config.toml")
    _, after = store.edit([SettingEdit(("web", "port"), 9000)])
    assert (after.web.port, store.load().web.port) == (9000, 9000)


@pytest.mark.parametrize(
    ("vocabulary", "added", "written"),
    [
        (
            "  known_genres = ['Hip-Hop']\n",
            ("Drone",),
            "  known_genres = ['Hip-Hop', \"Drone\"]\n",
        ),
        ("", ("hip hop", "Drone"), 'known_genres = ["hip hop", "Drone"]\n'),
    ],
    ids=["list", "unset"],
)
def test_known_genres_are_added_to_the_list_once_by_genre_key(
    tmp_path: Path, vocabulary: str, added: tuple[str, ...], written: str
) -> None:
    store = _store(tmp_path, CONFIG + vocabulary)
    returned = store.add_known_genres(["hip hop", "Drone", "drone"])
    assert (returned, store.path.read_text(encoding="utf-8")) == (
        added,
        CONFIG + written,
    )


def test_known_genres_without_a_vocabulary_table_create_it(tmp_path: Path) -> None:
    store = _store(tmp_path, CONFIG[: CONFIG.index("# The genres")])
    returned = store.add_known_genres(["Drone"])
    settings = store.load()
    assert (
        returned,
        settings.vocabulary.known_genres,
        settings.check.transcode_max_share,
    ) == (("Drone",), ("Drone",), 0.15)


def test_known_genres_are_appended_to_the_file_that_the_setting_names(
    tmp_path: Path,
) -> None:
    listed = tmp_path / "known-genres.txt"
    _ = listed.write_text("# known\nHip-Hop", encoding="utf-8")
    store = _store(tmp_path, CONFIG + f"  known_genres = '{listed}'\n")
    config = store.path.read_text(encoding="utf-8")
    added = store.add_known_genres(["hip hop", "Drone"])
    assert (
        added,
        listed.read_text(encoding="utf-8"),
        store.path.read_text(encoding="utf-8"),
    ) == (("Drone",), "# known\nHip-Hop\nDrone\n", config)


def test_concurrent_edits_both_land(tmp_path: Path) -> None:
    store = _store(tmp_path)
    edits = [
        SettingEdit(("web", "port"), 9000),
        SettingEdit(("check", "transcode_max_share"), 0.2),
    ]
    threads = [threading.Thread(target=store.edit, args=([edit],)) for edit in edits]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    settings = store.load()
    assert (settings.web.port, settings.check.transcode_max_share) == (9000, 0.2)
