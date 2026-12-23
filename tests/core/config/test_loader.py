from pathlib import Path

import pytest
from music_manager_runtime.errors import ConfigError

from beets_manager.core.config.loader import load_settings
from beets_manager.core.config.model import (
    Appearance,
    LinkKind,
    Settings,
    ShareTarget,
    Theme,
)


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    _ = path.write_text(text, encoding="utf-8")
    return path


def _bash_defaults(settings: Settings) -> dict[str, object]:
    check = settings.check
    return {
        "share": settings.share.targets,
        "ignore": settings.paths.ignore,
        "audio_content_pattern": check.audio_content_pattern.pattern,
        "band_edges_hz": check.band_edges_hz,
        "cutoff_drop_db": check.cutoff_drop_db,
        "transcode_max_share": check.transcode_max_share,
        "audible_dbfs": check.audible_dbfs,
        "min_sample_rate_hz": check.min_sample_rate_hz,
        "max_damaged_frames": check.max_damaged_frames,
        "signature_max_age_days": check.signature_max_age_days,
        "nice": settings.resources.nice,
        "io_class": settings.resources.io_class,
        "image_types": settings.import_.image_types,
        "share_on_import": settings.import_.share_on_import,
        "category_names": settings.vocabulary.category_names,
        "denied_genres": settings.vocabulary.denied_genres,
    }


def test_defaults() -> None:
    home = Path.home()
    assert _bash_defaults(load_settings(None)) == {
        "share": {
            "soulseek": ShareTarget(
                links=LinkKind.SYMLINK, root=home / "soulseek/share"
            )
        },
        "ignore": (),
        "audio_content_pattern": "audio|flac|mpeg|ogg|wave|iso media|asf",
        "band_edges_hz": (13000, 14000, 15000, 16000, 17000, 18000, 19000, 20000),
        "cutoff_drop_db": 30,
        "transcode_max_share": 0.10,
        "audible_dbfs": -90,
        "min_sample_rate_hz": 44100,
        "max_damaged_frames": 50,
        "signature_max_age_days": 3,
        "nice": 19,
        "io_class": "idle",
        "image_types": {"image/jpeg": "jpg", "image/png": "png"},
        "share_on_import": True,
        "category_names": {
            "classical": "Western Art Music",
            "experimental": "Contemporary Experimental",
            "electronic": "Electronic",
            "electronic music": "Electronic",
            "rock": "Rock",
            "folk": "Folk",
            "pop": "Pop",
            "jazz": "Jazz",
            "hip hop": "Hip Hop",
            "rap": "Hip Hop",
        },
        "denied_genres": (),
    }


def test_user_values_replace_defaults_and_keep_the_rest(tmp_path: Path) -> None:
    text = '[check]\nmax_damaged_frames = 10\naudio_extensions = ["FLAC"]\n'
    settings = load_settings(_write(tmp_path, text))
    check = settings.check
    observed = (check.max_damaged_frames, check.cutoff_drop_db, check.audio_extensions)
    assert observed == (10, 30, frozenset({"flac"}))


def test_share_on_import_can_be_turned_off(tmp_path: Path) -> None:
    text = "[import]\nshare_on_import = false\n"
    settings = load_settings(_write(tmp_path, text)).import_
    assert (settings.share_on_import, settings.image_types) == (
        False,
        {"image/jpeg": "jpg", "image/png": "png"},
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[share.targets.soulseek]\nroot = "~/elsewhere"\n', Path("elsewhere")),
        ('[share.targets.soulseek]\nroot = "/srv/share"\n', Path("/srv/share")),
    ],
)
def test_paths_expand_the_home_directory(
    tmp_path: Path, text: str, expected: Path
) -> None:
    targets = load_settings(_write(tmp_path, text)).share.targets
    # An absolute expected path replaces the home directory it is joined to.
    assert targets["soulseek"].root == Path.home() / expected


def test_a_user_target_joins_the_default_one(tmp_path: Path) -> None:
    text = '[share.targets.mirror_2]\nlinks = "hardlink"\nroot = "/srv/mirror"\n'
    assert load_settings(_write(tmp_path, text)).share.targets == {
        "soulseek": ShareTarget(
            links=LinkKind.SYMLINK, root=Path.home() / "soulseek/share"
        ),
        "mirror_2": ShareTarget(links=LinkKind.HARDLINK, root=Path("/srv/mirror")),
    }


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
        '[paths]\nshare = "/srv/share"\n',
        '[share.targets.soulseek]\nroot = "relative/share"\n',
        '[share.targets.soulseek]\nlinks = "copy"\n',
        '[share.targets.mirror]\nroot = "/srv/mirror"\n',
        '[share.targets.mirror]\nlinks = "hardlink"\n',
        '[share.targets."../up"]\nlinks = "hardlink"\nroot = "/srv/up"\n',
        '[share.targets."-x"]\nlinks = "hardlink"\nroot = "/srv/x"\n',
        '[share.targets.""]\nlinks = "hardlink"\nroot = "/srv/x"\n',
        '[paths]\nignore = ["relative/incomplete"]\n',
        "[check]\nband_edges_hz = [14000, 13000]\n",
        "[check]\nband_edges_hz = [13000, 13000]\n",
        "[check]\nband_edges_hz = [13000]\n",
        "[check]\ntranscode_max_share = 1\n",
        "[check]\ntranscode_max_share = 1.5\n",
        "[check]\ntranscode_max_share = -0.1\n",
        "[resources]\nnice = 20\n",
        "[import]\nshare_on_import = 2\n",
        '[resources]\nio_class = "realtime"\n',
        "[check\n",
        '[web]\ntheme = "material"\n',
        '[web]\nappearance = "auto"\n',
    ],
)
def test_invalid_config_raises(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(_write(tmp_path, text))


def _denied_genres(tmp_path: Path, value: str) -> tuple[str, ...]:
    text = f"[vocabulary]\ndenied_genres = {value}\n"
    return load_settings(_write(tmp_path, text)).vocabulary.denied_genres


def test_denied_genres_are_a_list(tmp_path: Path) -> None:
    value = '["Electronica", "Nu Jazz"]'
    assert _denied_genres(tmp_path, value) == ("Electronica", "Nu Jazz")


def test_denied_genres_are_the_lines_of_a_file(tmp_path: Path) -> None:
    listed = tmp_path / "denied-genres.txt"
    text = "# not proposed\n  Electronica \n\n   # indented comment\nNu Jazz\n\t\n"
    _ = listed.write_text(text, encoding="utf-8")
    assert _denied_genres(tmp_path, f'"{listed}"') == ("Electronica", "Nu Jazz")


def test_a_denied_genres_file_may_start_with_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    _ = (tmp_path / "denied-genres.txt").write_text("Électronica\n", encoding="utf-8")
    assert _denied_genres(tmp_path, '"~/denied-genres.txt"') == ("Électronica",)


@pytest.mark.parametrize(
    "contents",
    [None, b"Electronica\n\xff\xfe\n"],
    ids=["missing", "not-utf-8"],
)
def test_an_unreadable_denied_genres_file_raises(
    tmp_path: Path, contents: bytes | None
) -> None:
    listed = tmp_path / "denied-genres.txt"
    if contents is not None:
        _ = listed.write_bytes(contents)
    with pytest.raises(ConfigError):
        _ = _denied_genres(tmp_path, f'"{listed}"')


@pytest.mark.parametrize("value", ['"denied-genres.txt"', "3", "[1]"])
def test_denied_genres_of_another_form_raise(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError):
        _ = _denied_genres(tmp_path, value)


def test_missing_explicit_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(tmp_path / "absent.toml")


def test_the_web_defaults_are_no_folder_port_8338_studio_and_system_default() -> None:
    web = load_settings(None).web
    assert (web.folder, web.port, web.host, web.theme, web.appearance) == (
        None,
        8338,
        "beets-manager",
        Theme.STUDIO,
        Appearance.SYSTEM_DEFAULT,
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            '[web]\ntheme = "liner_notes"\nappearance = "dark"\n',
            (Theme.LINER_NOTES, Appearance.DARK),
        ),
        (
            '[web]\ntheme = "instrument_panel"\nappearance = "light"\n',
            (Theme.INSTRUMENT_PANEL, Appearance.LIGHT),
        ),
    ],
)
def test_a_theme_and_an_appearance_load(
    tmp_path: Path, text: str, expected: tuple[Theme, Appearance]
) -> None:
    web = load_settings(_write(tmp_path, text)).web
    assert (web.theme, web.appearance) == expected


def test_the_web_folder_expands_the_home_directory(tmp_path: Path) -> None:
    text = '[web]\nfolder = "~/x"\n'
    assert load_settings(_write(tmp_path, text)).web.folder == Path.home() / "x"


@pytest.mark.parametrize("port", [0, 65536])
def test_a_web_port_outside_1_to_65535_raises(tmp_path: Path, port: int) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(_write(tmp_path, f"[web]\nport = {port}\n"))


@pytest.mark.parametrize("host", ["music", "beets-manager.home.arpa", "a" * 63])
def test_a_dns_name_loads_as_the_web_host(tmp_path: Path, host: str) -> None:
    text = f'[web]\nhost = "{host}"\n'
    assert load_settings(_write(tmp_path, text)).web.host == host


@pytest.mark.parametrize(
    "host",
    ["", "Beets", "-beets", "beets-", "beets..manager", "beets_manager", "a" * 64],
)
def test_a_web_host_that_is_not_a_lowercase_dns_name_raises(
    tmp_path: Path, host: str
) -> None:
    with pytest.raises(ConfigError):
        _ = load_settings(_write(tmp_path, f'[web]\nhost = "{host}"\n'))


@pytest.mark.parametrize("listed", [False, True], ids=["list", "file"])
def test_known_genres_are_a_list_or_the_lines_of_a_file(
    tmp_path: Path, *, listed: bool
) -> None:
    value = '["Drone", "Minimalism"]'
    if listed:
        known = tmp_path / "known-genres.txt"
        _ = known.write_text("Drone\n# a comment\nMinimalism\n", encoding="utf-8")
        value = f'"{known}"'
    text = f"[vocabulary]\nknown_genres = {value}\n"
    vocabulary = load_settings(_write(tmp_path, text)).vocabulary
    assert (vocabulary.known_genres, vocabulary.known_categories) == (
        ("Drone", "Minimalism"),
        (),
    )


def test_the_schema_of_a_genre_list_takes_a_list_or_a_path() -> None:
    schema = Settings.model_json_schema(by_alias=True)
    genre_list = {
        "anyOf": [{"items": {"type": "string"}, "type": "array"}, {"type": "string"}]
    }
    assert (
        schema["$defs"]["VocabularySettings"]["properties"]["known_genres"]["$ref"],
        schema["$defs"]["GenreList"],
    ) == ("#/$defs/GenreList", genre_list)
