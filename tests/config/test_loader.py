from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import ConfigError

from beets_manager.config.loader import TomlTable, deep_merge, load_settings

if TYPE_CHECKING:
    from beets_manager.config.model import Settings


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    _ = path.write_text(text, encoding="utf-8")
    return path


def _bash_defaults(settings: Settings) -> dict[str, object]:
    check = settings.check
    return {
        "share": settings.paths.share,
        "replaced": settings.paths.replaced,
        "replaced_log": settings.paths.replaced_log,
        "archive_subfolder": settings.paths.archive_subfolder,
        "ignore": settings.paths.ignore,
        "audio_content_pattern": check.audio_content_pattern.pattern,
        "band_edges_hz": check.band_edges_hz,
        "cutoff_drop_db": check.cutoff_drop_db,
        "audible_dbfs": check.audible_dbfs,
        "min_sample_rate_hz": check.min_sample_rate_hz,
        "max_damaged_frames": check.max_damaged_frames,
        "signature_max_age_days": check.signature_max_age_days,
        "nice": settings.resources.nice,
        "io_class": settings.resources.io_class,
        "image_types": settings.import_.image_types,
    }


def test_defaults() -> None:
    home = Path.home()
    assert _bash_defaults(load_settings(None)) == {
        "share": home / "soulseek/share",
        "replaced": home / "music_uncategorized/replaced",
        "replaced_log": home / "music_uncategorized/replaced.log",
        "archive_subfolder": "music_archive",
        "ignore": (),
        "audio_content_pattern": "audio|flac|mpeg|ogg|wave|iso media|asf",
        "band_edges_hz": (13000, 14000, 15000, 16000, 17000, 18000, 19000, 20000),
        "cutoff_drop_db": 30,
        "audible_dbfs": -90,
        "min_sample_rate_hz": 44100,
        "max_damaged_frames": 50,
        "signature_max_age_days": 3,
        "nice": 19,
        "io_class": "idle",
        "image_types": {"image/jpeg": "jpg", "image/png": "png"},
    }


def test_user_values_replace_defaults_and_keep_the_rest(tmp_path: Path) -> None:
    text = '[check]\nmax_damaged_frames = 10\naudio_extensions = ["FLAC"]\n'
    settings = load_settings(_write(tmp_path, text))
    check = settings.check
    observed = (check.max_damaged_frames, check.cutoff_drop_db, check.audio_extensions)
    assert observed == (10, 30, frozenset({"flac"}))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[paths]\nshare = "~/elsewhere"\n', Path("elsewhere")),
        ('[paths]\nshare = "/srv/share"\n', Path("/srv/share")),
    ],
)
def test_paths_expand_the_home_directory(
    tmp_path: Path, text: str, expected: Path
) -> None:
    # An absolute expected path replaces the home directory it is joined to.
    assert load_settings(_write(tmp_path, text)).paths.share == Path.home() / expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[paths]\nignore = ["~/incomplete", "*/partial/*"]\n', ("incomplete", "*")),
    ],
)
def test_ignore_entries_accept_globs_and_home_paths(
    tmp_path: Path, text: str, expected: tuple[str, str]
) -> None:
    ignore = load_settings(_write(tmp_path, text)).paths.ignore
    assert (Path(ignore[0]).name, ignore[1][0]) == expected


@pytest.mark.parametrize(
    "text",
    [
        "[check]\nunknown_key = 1\n",
        "[unknown_section]\nkey = 1\n",
        '[paths]\nshare = "relative/share"\n',
        '[paths]\nignore = ["relative/incomplete"]\n',
        "[check]\nband_edges_hz = [14000, 13000]\n",
        "[check]\nband_edges_hz = [13000, 13000]\n",
        "[check]\nband_edges_hz = [13000]\n",
        "[resources]\nnice = 20\n",
        '[resources]\nio_class = "realtime"\n',
        "[check\n",
    ],
)
def test_invalid_config_raises(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(_write(tmp_path, text))


def test_missing_explicit_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(tmp_path / "absent.toml")


@pytest.mark.parametrize(
    ("base", "override", "expected"),
    [
        ({"a": {"b": 1, "c": 2}}, {"a": {"b": 3}}, {"a": {"b": 3, "c": 2}}),
        ({"a": {"b": 1}}, {"a": 5}, {"a": 5}),
        ({"a": 1}, {"a": {"b": 2}}, {"a": {"b": 2}}),
        ({"a": [1, 2]}, {"a": [3]}, {"a": [3]}),
        ({}, {"x": "y"}, {"x": "y"}),
    ],
)
def test_deep_merge(base: TomlTable, override: TomlTable, expected: TomlTable) -> None:
    assert deep_merge(base, override) == expected
