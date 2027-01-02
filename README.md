# beets-manager

beets-manager checks downloaded music, imports it into a beets library, and shares
library albums in share folders, as symlinks or hard links. It loads beets as a Python library from its own
installation, the bundled beets. The system beets, which the operating system's
package manager installs, provides the `beet` command.

## Install and update

Prerequisites: [uv](https://docs.astral.sh/uv/), and `ffmpeg`, `ffprobe`, `flac`,
`file`, and `clamscan` on `PATH`; `clamdscan` is used when clamd answers; and
Node.js 22.18 or later with `npm` on `PATH`, which building the package runs: the
wheel build runs `npm ci` and `npm run build` in `web/` to build the web app. Each
command checks only the programs it runs. It stops with exit code 2 when one of
them is missing, when a version option exits with a nonzero status, or when the
version option of `beet` prints no version number. When the version option of any
other program prints no version number, the command runs, and
`beets-manager doctor` reports a warning for that program.

Install the newest commit of the default branch on GitHub with:

```bash
uv tool install --python 3.14 git+https://github.com/exbotanical/beets-manager
```

The command installs `beets-manager` into `~/.local/bin` from a uv tool environment,
with the newest dependency versions that `pyproject.toml` allows. To update, run the
same command with `--reinstall`, which fetches the newest commit. When
`~/.local/bin` is not on `PATH`, `uv tool update-shell` adds it.

## beets versions

Opening `library.db` migrates its schema to the version of the beets that opens
it, and both the bundled beets and the system beets open it. Each command that
opens the library therefore first compares the bundled beets and the `beet` on
`PATH` with the beets versions that `pyproject.toml` declares. When either is
outside that range, the command leaves the library closed and exits with code 2;
when both are inside it and differ, the command prints a warning. Commands that do
not open the library, such as `check`, skip the comparison. `beets-manager doctor`
prints both versions and the range.

When the system beets is updated to a version outside the range:

1. Widen the beets range in `pyproject.toml` to include the new version, and run
   `uv lock --upgrade-package beets` so that the tests run against that version.
2. Run `scripts/check.bash` and `uv run pytest -m integration`.
3. Record the passing run in `src/beets_manager/actions/doctor/tested.toml`, as the
   Development section describes.
4. After the change reaches GitHub, update the installation as the Install and
   update section describes.

## Configuration

The configuration is `~/.config/beets-manager/config.toml`, or the file that the
global `--config PATH` names; a missing file means the defaults. Every default is
in `src/beets_manager/core/config/defaults.toml`, and a user file replaces any of
them. An invalid file stops every command with exit code 2.

| Table                  | Keys                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[paths]`              | `ignore` (paths or globs that no command scans or selects, such as the folder of a download client's partial downloads), `replaced` (where `import` moves the folder of each album that it replaces)                                                                                                                                                                                                                                                                                                                   |
| `[share.targets.NAME]` | `links` (`symlink` or `hardlink`), `root` (the folder that the target shares albums in), `device` (an Android device over USB that receives a copy of the root; see [Devices](#devices)); the Sharing section describes targets                                                                                                                                                                                                                                                                                        |
| `[beets]`              | `config_dir` (the beets configuration directory; unset means beets' own lookup), `disabled_plugins`                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `[lookup]`             | `musicbrainz_search_limit`, `discogs_search_limit` (unset means beets' `discogs.search_limit`), `stop_after_source_errors`, `group_release_limit` (see Metadata sources)                                                                                                                                                                                                                                                                                                                                               |
| `[check]`              | `audio_extensions`, `image_extensions`, `note_extensions`, `lossless_codecs`, `audio_content_pattern`, `image_content_pattern`, `band_edges_hz`, `cutoff_drop_db`, `transcode_max_share` (see Plans), `transcode_disc_verification` (`true` or `false`, default `true`; see Disc verification), `audible_dbfs`, `min_sample_rate_hz`, `max_damaged_frames`, `signature_max_age_days`, `malware_parallel_scans` (the clamdscan processes that run at once, at most `workers`; keep it at or below clamd's `MaxThreads`) |
| `[import]`             | `image_types` (MIME type of each image kept, and the extension it gets), `share_on_import` (`true` or `false`, default `true`: after an `import` that imports an album, share the albums that it imported in every share target and remove the links of the albums that it replaced; the Commands section describes it)                                                                                                                                                                                                |
| `[vocabulary]`         | `category_names` (each genre that names a category, and that category; `import` drops such a genre from its proposals), `denied_genres` (the genres that `import` never proposes: a list, or the path of a file of them), `known_genres` and `known_categories` (the genres and categories that the web app's pickers offer beside the library's, each a list or the path of a file of them; only the web app reads them)                                                                                              |
| `[web]`                | `folder` (the folder whose releases the web app's home view lists; no default), `port` (default `8338`; a change takes effect at the next start of `serve`, and `serve --port` overrides it), `host` (the name, besides `127.0.0.1` and `localhost`, at which a browser opens the web app, such as through a proxy on port 80; a lowercase DNS name, default `beets-manager`; a change takes effect at the next start of `serve`)                                                                                      |
| `[appearance]`         | `theme` (the web app's theme while the selection file names none; default `default`), `themes_dir` (the folder of the custom themes; default `$XDG_CONFIG_HOME/beets-manager/themes`); see [Appearance and themes](#appearance-and-themes)                                                                                                                                                                                                                                                                             |
| `[resources]`          | `workers` (0 means one per physical core), `nice`, `io_class`                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `[logging]`            | `level`, `max_bytes`, `backup_count`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `[output]`             | `heartbeat_seconds` (the interval of progress lines when stderr is not a terminal or `TERM` is `dumb`)                                                                                                                                                                                                                                                                                                                                                                                                                 |

Paths may start with `~`; every other path must be absolute.

## Releases

A release is one folder: its files are directly in it, or in folders directly in
it, one per disc or side. A folder is a release when it has an audio file directly
in it, or when every folder in it that contains audio files is named as a disc or
a side: the name contains `disc`, `disk`, `cd`, `cassette`, `digital media`, `vinyl`,
or `lp` followed by a number, or `side` followed by a number or a letter, as in
`CD1`, `Disc 2`, or `Side A`. Audio is a file whose extension is in
`check.audio_extensions`. A release with an audio file more than one folder below
it is not valid, and is skipped with a warning.

`check`, `import`, and `status` take zero or more PATHs. A PATH that is a release
selects that release; any other PATH selects each folder directly in it, so that
`import ~/Downloads/music` selects each release in that folder. Without a PATH,
the current directory is the PATH. A PATH that does not exist is read as a glob,
such as `'Steve Reich*'`; a PATH or a glob that names no folder stops the command
with exit code 2. A folder directly in a PATH that is not a valid release,
such as one without audio files or one whose audio files are in folders not named
as discs, is skipped with a warning that states the reason. A release inside
another selected release is skipped in the same way.

A command reports on and changes only the releases that its PATHs select. A
release's plan stays in the cache until the release's files change or its cache
file is removed, and a command reads only the plans of the releases that it
selected. The one exception is an import that a crash or a signal interrupted:
the next command that takes the lock settles it first, after the notice
`settling N imports that an earlier run interrupted`, and names each settled
import as `completed the interrupted earlier import of FOLDER` or
`rolled back the interrupted earlier import of FOLDER`.

`--exclude GLOB` leaves out each candidate folder that the glob matches, whether
the PATH named it or a PATH stands for it; it is repeatable. A glob without a `/`
matches the folder's name, and any other glob its absolute path, in which `*` also
matches `/`. `paths.ignore` always leaves out what it matches, folders and files
alike, such as the folders of a download client's partial downloads and received
files.

## Plans

Each release has a plan: the state of each of its components. A component judges
one property of the release and passes or fails it; one whose dependency did not
pass is blocked by that dependency. The components, in the order they run:

| Component      | Passes when                                                                                                                             | `--skip-check` skips it |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| `malware`      | ClamAV finds no signature in any file                                                                                                   | no                      |
| `content`      | `file` describes each audio file as audio and each image as an image                                                                    | no                      |
| `decode`       | ffmpeg decodes each audio file with at most `check.max_damaged_frames` damaged frames                                                   | yes                     |
| `flac`         | `flac -t` passes the FLAC stream of each FLAC file                                                                                      | yes                     |
| `transcode`    | at most `check.transcode_max_share` of the lossless files that it measures have the spectral cutoff of a lossy source                   | yes                     |
| `type`         | always; it counts the files that are neither audio nor artwork                                                                          | yes                     |
| `match`        | a release of an enabled metadata source fits the files at the similarity threshold of beets; it runs after `malware` and `content` pass | no                      |
| `completeness` | each track of the matched release, as its source lists them, has a file, and each audio file has a track; it runs after `match` passes  | yes                     |
| `library`      | the release is outside the library folder, and no library album blocks it that the import cannot replace; it runs after `match` passes  | no                      |

The `flac` check pipes each FLAC file to one `flac -t -s -` run without the tags
that follow its FLAC stream: an ID3v1 or ID3v1.1 tag (the last 128 bytes, starting
with `TAG`), a Lyrics3v2 tag before an ID3v1 tag (ending with its size and
`LYRICS200`), and an APEv2 tag before either (a footer that starts with
`APETAGEX`, with the size it declares, and the header that its flags announce).
libFLAC finds no frame sync in such a tag and reports lost sync. The status of
that run is the check's result, so damaged frames, an MD5 that differs from
STREAMINFO, and a truncated stream still fail. Bytes of the stream that only look
like a tag are left out too, so the shortened stream fails the test. A file that has such tags passes with
the note `flac -t skips the tags after the FLAC stream: ID3v1`, which `-v` prints
in its release; flac itself skips ID3v2 tags before the stream.

The `transcode` check measures each lossless file, by `check.lossless_codecs`,
that ffmpeg decodes to band levels. Of the N files that it measures in a release,
up to floor(`check.transcode_max_share` × N) may have a cutoff: each cutoff is then
a warning, which needs no override, and the release passes. When more files have
one, each cutoff is a failure. `share sync` applies the same rule to each album
folder. The share is read as the decimal it is written as, so 0.29 of 100 files
allows 29. With the default `0.10`:

| Measured files (N) | The release passes with | The release fails with |
| ------------------ | ----------------------- | ---------------------- |
| 1–9                | no cutoff               | 1 or more cutoffs      |
| 10–19              | at most 1 cutoff        | 2 or more cutoffs      |
| 20–29              | at most 2 cutoffs       | 3 or more cutoffs      |

A release that fails the `transcode` check passes when AccurateRip or CTDB
confirms that its audio is a CD's, as [Disc verification](#disc-verification)
describes.

A plan is accepted when every component passes. `--skip-check` also accepts a plan
whose only failures are of components that it skips; it never accepts a component
that failed `malware`, `content`, `match`, or `library`, one that did not run, or
one that a dependency blocked.

Each component's result is cached per release, under a key of the component's
version, the release's fingerprint, and the results of the components that it
depends on. The fingerprint covers the path, size, and modification time of each
file under the release. A result is fresh while its key is unchanged; a command
runs only the components without a fresh result. Any change to a release's files makes
its plan stale, and every component runs again; a change of a match runs
`completeness` and `library` again. `library` also runs again in each command that
runs components, since the library changes apart from the release; it reads the
library, computes the library path of each file for the album that the import
replaces, and looks nothing up, and `status` shows its last result. A check
component's version includes the
`[check]` settings, and its verdict comes from the measurements that the
measurement cache keeps per file content, so a change of a setting judges each
file again without measuring it again. A failure that a metadata source error
caused is not cached, so the next command looks the release up again.

The results of the checks and of the lookups are kept apart, in one JSON file per
release each, named by the SHA-256 of the release's path. A file that cannot be
read skips only its release, with a warning that names the file; deleting the file
plans the release again. A path whose bytes are not UTF-8, as a download's folder name
can be, is stored in these files and in the import journals as
`{"bytes": "<hex>"}`, the hex of its bytes; every other path is stored as its
text. The commands print such a path as its own bytes, as `ls` does.

The match result also keeps, for each file, its beets fields after the match and
the changes that its import makes to its tags apart from its genres, both by beets'
field names and by the keys of the file's format; the web app shows them.

## Metadata sources

beets searches the metadata sources, scores the candidates, and tags the files.
beets-manager matches with each registered source whose beets plugin the beets
configuration loads: MusicBrainz and Discogs, and the manual source. A candidate of
a loaded source that is not registered does not count.

The manual source is the beets plugin `manualrelease`, which beets-manager installs
as the module `beetsplug.manualrelease` and adds to the plugins of its own beets at
the start of each command. The beets configuration does not name it, so the system
`beet` never loads it. It searches nothing: it finds a release only by its ID, which
[Manual releases](#manual-releases) describes.

Each source declares what beets does not unify across sources: its plugin's name, the
data source name of its candidates, the library field that stores its release
IDs, and the beets options that its settings set. When MusicBrainz is
enabled, `import` sets `musicbrainz.search_limit` to
`lookup.musicbrainz_search_limit` and `musicbrainz.genres` to `yes`, because beets
reads no MusicBrainz genres without it; when Discogs is enabled and
`lookup.discogs_search_limit` is set, it sets `discogs.search_limit` to that value. Each limit
sets how many candidates beets fetches from its source for a release: one search,
then one lookup per candidate. beets sends at most one MusicBrainz request per
second and retries a failed request up to 6 times.

To add a source, enable its beets plugin, add a subclass of `MetadataSource` to
`src/beets_manager/core/lookup/sources.py`, and add an instance of it to `SOURCES`:

```python
class FakeSource(MetadataSource):
    name: ClassVar[str] = "fakesource"  # the beets plugin
    label: ClassVar[str] = "FakeSource"  # the data source of its candidates
    id_field: ClassVar[str] = "mb_albumid"  # the album field of its release IDs


SOURCES: tuple[MetadataSource, ...] = (MusicBrainz(), Discogs(), FakeSource())
```

`tests/sources.py` registers the test suite's source in this way. A source whose
settings set beets options overrides `options`, as `MusicBrainz` and `Discogs` do.

beets matches a release whose search or lookup fails at one source against the
other sources. When one source fails on `lookup.stop_after_source_errors` releases
in a row, `import` looks up no further release, prints one notice that names the
source, and lists the releases not looked up; it imports
the accepted plans of the other releases. A release that the source answers resets
its count.

beets passes an ID to every enabled metadata source. MusicBrainz takes any text
that contains a release ID, such as `https://musicbrainz.org/release/ID`; Discogs
takes the release number as `123`, `r123`, or `[r123]`, or a `discogs.com` release
URL.

An ID can name a release group instead: a MusicBrainz release group by its URL,
`https://musicbrainz.org/release-group/ID`, or a Discogs master as `m123`, `[m123]`,
or a `discogs.com` master URL. A bare MBID names a release. beets-manager lists the
releases of the group with the format of each of their media, and beets scores at
most `lookup.group_release_limit` of them, by default 10: the born-digital releases
(MusicBrainz `Digital Media`, Discogs `File`) first, then those of other media
without sides, such as CDs, then those whose every medium has sides, each in the
order that the source lists them. The release that scores best is the match. A
group that the source cannot list, or that has no release, matches nothing.

Media with sides number their tracks by side, as `A1`, `B2`, or `C`: vinyl,
cassette, shellac, acetate, flexi-disc, lathe cut, microcassette, cartridge,
PlayTape, HiPac, Elcaset, DCC, reel-to-reel, and Edison and Pathé discs, by the
format names of MusicBrainz and Discogs with any size such as `12"` ignored; the
Discogs formats `Box Set` and `All Media` count as no medium. A match is sided
when every release of its release group is on media with sides, as with an album
issued only on cassette; a release of no group is the only release of its music,
and its medium decides. A release of no known format counts as one without sides,
and so does every release of a group that the source cannot list, after a warning.
`import` sets the album and item field `sided` to `True` or `False`, which the beets
path formats can read; a beets configuration that reads it declares it in `types`
as `sided: bool`, because beets reads an undeclared field as text, and the text
`False` is true in an inline field.

## Commands

Results go to stdout; progress and notices go to stderr. On a terminal, each phase
of a command has one progress display, redrawn in place until the phase ends: the
files or releases done, the bytes done, the rate, the elapsed time, and the ETA,
then one row per item in progress with a spinner and that item's elapsed time.
When stderr is not a terminal or `TERM` is `dumb`, a progress line is printed
every `heartbeat_seconds` instead. When stdout is a terminal as well, results are
written through the progress display's console on stderr, which prints them above
the display.

`check` and `import` print the plan of each release: `PASS` or `FAIL` and the
release's folder, then one line per component that did not pass, with its reason;
a check names its first failing file and counts the other files that fail it. A failure that
`--skip-check` would skip ends with `(--skip-check skips it)`; one that it skips
reads `overridden`; a `malware` failure ends with `(cannot be overridden)`. After the components come the matched release, the folder
that it would get in the library, the next two candidates, the library album that
it would replace, a line that counts the files that are neither audio nor
artwork, such as an `.m3u`, `.sfv`, or `Thumbs.db` file, and lists their
extensions, and a line that counts the files with a warning and names each check
with the detail of each of its warnings, such as a file's damaged-frame count.
Such files fail no command; the import deletes them unless `import.image_types`
keeps them by their content.

Every warning and error logged, including those of beets and its libraries, goes
to the log file with its traceback. `-v` also prints one line for each of them on
stderr, a line for each file done, and the lines that the default output
condenses: every component of a release, each finding of each check, the file of
each track, the folder and destination of each album that `import` asks no
question about, and each image moved and file deleted by `import`. The log file
records those lines without `-v`. `-q` prints no progress and no informational
notices, only warnings and errors. `beets-manager COMMAND --help` lists each
command's options.

```bash
# Check the releases in the current directory for malware, damage, and transcodes.
beets-manager check

# Plan and import each release in a folder but one; --dry-run prints every change.
beets-manager import ~/Downloads/music --exclude 'Bootleg*' --dry-run
beets-manager import ~/Downloads/music --exclude 'Bootleg*'

# Match one release against one release ID, then import it.
beets-manager import ~/Downloads/music/album --id 1a2b3c4d-...

# Ask for the release ID of each release that no release fits, then import.
beets-manager import --identify

# Print the cached plan of each release; -v prints every component.
beets-manager status
beets-manager -v status 'Steve Reich*'

# Share an artist's albums in the target soulseek, list the target's rules, and
# make the target match them.
beets-manager share add soulseek --artist 'Nurse With Wound'
beets-manager share list soulseek
beets-manager share sync soulseek --dry-run

# Share an album whose cover fails the content check, with the reason recorded.
beets-manager share sync soulseek --skip-check '*/Drumming/cover.jpg' --reason 'scan of the sleeve'

# Rewrite the tags of an artist's albums by the source of each release.
beets-manager write albumartist:Reich --dry-run
beets-manager write albumartist:Reich

# Set sided on every library album, and rematch the vinyl and cassette releases
# of the albums outside the category Jazz to releases without sides.
beets-manager rematch --keep category:Jazz --dry-run
beets-manager rematch --keep category:Jazz

# Rematch one album against the releases of a Discogs master.
beets-manager rematch 'album:The Beauty Bath' --id m622000

# Decode and test library files to find damage on disk.
beets-manager audit 'albumartist:Godz'

# Show the measurement cache; prune stale rows; clear all but malware results.
beets-manager cache stats
beets-manager cache prune --dry-run
beets-manager cache clear

# Report tool and beets versions, clamd, signatures, folders, the lock, journals,
# and share drift.
beets-manager doctor

# Serve the web app on http://127.0.0.1:8338/ until a signal stops it; --port
# serves it on another port.
beets-manager serve
beets-manager serve --port 8340

# Print the bash completion script.
beets-manager completion > ~/.local/share/bash-completion/completions/beets-manager
```

`serve` serves the web app, which [Web app](#web-app) describes, on 127.0.0.1 at
`web.port`, or at the port that `--port PORT` names, until SIGINT or SIGTERM stops
it, and then exits with code 130 or 143.
It exits with code 75 after a Settings save that changes `[beets]` or `[lookup]`,
which beets reads once per process, so that its service manager starts it again.
It stops with exit code 2 when the installation has no built web app.

`check` runs the check components of each release, and no lookup, and ends with
one notice that counts the releases that passed, failed, and were skipped. It exits
with code 1 when a release fails a check or a folder is skipped. `--skip-check`
passes a release whose only failures are of checks that it skips, so that only a
failure of `malware` or `content` makes the exit code 1.

`status` prints the cached plan of each release and runs nothing: one row per
release with the plan's state, each component's state, and the release's folder.
A plan is `accepted`, `failed` when a component failed, `stale` when its release
changed since its results, or `pending` when a component has not run. A component
reads `pass`, `fail`, `blocked`, or `-` for not run. `-v` prints the plan of each
release as `import` prints it, with every component.

`import` runs each component without a fresh result, prints each release's plan,
and then imports every release whose plan is accepted. It skips, with a warning
that states the reason, each release whose plan is not accepted; each release that
it would import through a source that this run does not look up; the second of
two releases whose beets `import.duplicate_keys` fields, by default the album
artist and the album, match as names do below; and each release that vanished or
changed since its plan. It imports each release as a whole or not at all. When
an album fails to import, beets-manager rolls it back and imports the next album.
After its summary, `import` lists each skipped release with its reason, and each
album that failed with its error. It exits with code 0 when it imported every
selected release, or skipped a release only because an answer declined it, and
with code 1 when it skipped a release for any other reason or an album failed to
import.

`import --id ID` matches its one release against the release that ID names, or
against the releases of the release group that it names, at any similarity. The cache keeps that match under the ID, and only a run with the same
`--id` reads it: `status` shows the release's `match` as not run, and an `import`
without `--id`, such as `import --identify`, matches the release again.

`import --identify` asks about each release whose plan fails only because no
release fits it, as every source answered: beets found no candidate, or the
best candidate is below the similarity threshold. It prints the release with its
reason and best candidate, and asks `MusicBrainz or Discogs release ID, or m to describe it (Enter skips, q quits):`, which names the searched sources. An ID, of a release or of a release group,
matches the release as `import --id` does, and prints its new plan; `m`
describes the release in a sheet, as [Manual releases](#manual-releases) describes.
When the plan is accepted, the release is imported with the others, and otherwise
the command asks again. Enter moves to the next release; `q`, the end of standard input, or
Ctrl+C and then Enter stops asking. The command then prints the counts of releases
identified, skipped, and still unmatched, and imports every accepted plan. It
rejects `--dry-run` and `--id`.

`import` asks every question of every album before the first import. The
questions of an album whose check failures `--skip-check` accepts ask for a
justification of each such check, as [Check overrides](#check-overrides)
describes. The questions of an album with missing tracks, which only `--skip-check` accepts,
include `import it incomplete? [y/N]`. `import` replaces the library album that
blocks a release, because the album has the release, beets would skip the
release as its duplicate, or the album's album artist and album match the
release's, when exactly one library album blocks it, every file of that album is
in one folder, and that folder is inside the library and is not the library
folder. When one of these conditions is false, the release fails its `library`
component with a reason that names the condition. Two names match when their
Unicode NFKC forms are equal after ignoring letter case, spaces, hyphens, `&`, the
word `and`, and punctuation other than `/`, as genres match; a name without a
letter or a digit, such as `!!!`, matches a name equal to it after ignoring letter
case. When a plan replaces a library album, the questions of that album include `replace it? [y/N]`, after a
warning that names the library album by album artist, album, year, the file
formats that beets records for its tracks (such as `AAC`, `ALAC`, `FLAC`, and
`MP3`), and folder. An answer of `y` or `yes` imports the album, removes the
library album's rows without deleting its files, moves its folder to
`paths.replaced/RUN/PATH`, prints `replaced: FOLDER moved to TARGET`, and moves the
imported album to the path it has without the old album beside it; the old folder
stays in place when other library tracks are in it. `RUN` is the date and time
that the command started, such as `20261201T221500`, and `PATH` is the folder's
path in the library; a `TARGET` that exists already gets ` (2)`, ` (3)`, and so on.
The default `paths.replaced` is `/tmp/beets-manager/replaced`, so a replaced folder
stays until the next reboot clears `/tmp`. When `paths.replaced` is on another
filesystem than the library, such as a tmpfs `/tmp`, the move copies the folder
and then deletes it; a copy that fails, such as on a full filesystem, deletes the
partial copy and keeps the folder, and the next command that settles interrupted
imports tries the move again. Any other answer skips the album with the reason
`not replacing FOLDER`. With `--dry-run`, the command asks the same question and
prints the removal and the move without making them.

`import` proposes a category and at most five genres for each album, from the
library as it is when the import asks its questions. Two genres match when they
are equal after ignoring letter case, spaces, hyphens, `&`, the word `and`, and
punctuation other than `/`. The genres come from four sources, in this order: the
genres of the library album that the import replaces, the matched release's genres
in its metadata source (the Discogs styles, or the MusicBrainz genres), the genres
of the artist's library albums, most common first, and the genres in the files'
tags, most frequent first. The sheet comments each genre and category of the
replaced album with `# from the album it replaces`. A genre that names a
category is dropped: a library category, or a key of `vocabulary.category_names`.
A genre that an earlier source proposed is proposed once. A genre takes the
spelling of the most library albums that have it; a genre that no library album has
gets Title Case, in which `a`, `and`, `in`, `of`, and `the` stay lower case after
the first word, and each part after a hyphen is capitalised.

`import` proposes no genre of `vocabulary.denied_genres`, from any source, and the
sheet does not list one among the genres of library albums. The key is a list of
genres, or the path of a UTF-8 file with one genre per line, in which surrounding
whitespace is ignored and blank lines and lines starting with `#` are skipped:

```toml
[vocabulary]
denied_genres = ["Electronica", "Nu Jazz"]
```

```toml
[vocabulary]
denied_genres = "~/.config/beets-manager/denied-genres.txt"
```

A missing or unreadable file, or one that is not UTF-8, stops every command with
exit code 2. A genre is denied when it matches an entry as two genres match, with
accents ignored as well, so the entry `Electronica` denies `Electronica`,
`electronica`, `Électronica`, and `ELECTRÓNICA`, and neither `Electronic` nor
`Electronica Jazz`, and the entry `Avantgarde` denies `Avant-Garde` and
`avant garde`. A denied genre still counts towards
the proposed category, and a genre typed into the sheet is imported as written,
denied or not. With the global `--verbose`, `import` prints a line for each album
that names the denied genres it does not propose.

The category is the category of the library album that the import replaces.
Without one, it is the most common category of the library's albums by the same album artist. Without one, it is the category of the library albums that share the most
proposed genres, each album counting once per shared genre; a tie goes to the
category of more library albums, and then to the category that sorts first. Without
one, it is the library category that the most dropped genres of the release and of
the files' tags name, through `vocabulary.category_names`, the release's genre first
on a tie. Without one, `import` proposes no category: the sheet comments its empty
category with `# no category proposed`, and the web app shows no proposal.

After the questions, `import` writes one TOML file, the sheet, with an `[[album]]`
table for each album that the answers keep. The sheet is a new file in
`~/.local/state/beets-manager/import/` whose name starts with the date and time of
the run. The command prints one line with its absolute path and waits:

```text
edit /home/me/.local/state/beets-manager/import/20261130T221500-k3j9x2a1.toml, save it, then press Enter; q then Enter imports nothing:
```

After Enter, the command reads the sheet; `--dry-run` waits for it as well. Each
table contains the album's `folder`, its release match as a comment, and its
proposed `category` and `genres`, each followed by its source as a comment; the
comments at the top of the file list the categories and genres of library albums.
A `folder` whose bytes are not UTF-8 is written as its cp1252 reading, as the web
app shows it, and the table that names that reading sets that folder. When two
folders of the run read as one name, the sheet gets an `# ERROR:` comment that
names both by their bytes, each byte that is not ASCII as a `\x` escape, and the
two releases need separate runs.

```toml
[[album]]
# match: 97.5%  Steve Reich - Drumming (1974), 2 tracks, Discogs 440955
folder = "/home/me/Downloads/music/Drumming"
category = "other" # from albums by Steve Reich
genres = [
    "Minimalism", # from Discogs release
    "Classical", # from albums by Steve Reich
]
```

A file saved unchanged accepts every proposal, and `genres = []` or `genres = "-"`
sets no genres. `import` sets the beets option `lastgenre.auto` to `no`, so that
the `lastgenre` plugin leaves the genres that the sheet sets. When the file is not
valid TOML, contains a key other than `folder`, `category`, and `genres`, gives a
value of another type or an empty category, or does not list each album exactly
once, the command rewrites the sheet with one `# ERROR:` comment per problem at the
top, prints its path again, and waits for Enter again. When the sheet sets
categories or genres that no library album has, the command names them and asks
`use them? [y/N]` once for the whole sheet; any answer other than `y` or `yes` adds
an `# ERROR:` comment that names the refused values and waits again. An answer of
`q` at the path prompt, or the end of standard input, imports nothing, keeps the
sheet and the plans, and exits with code 1. Once the sheet is accepted, the command
removes it and prints its path; with `--dry-run`, it keeps the sheet and prints
where it is. `import` needs a terminal on standard input, and exits with code 2
before it selects a release without one.

After an album is imported, `import` moves the other images of its folder, by the
MIME types of `import.image_types`, into the album, deletes the folder with its
other files, removes the release's cached plan, and prints one line that counts
the images moved and the files deleted. A release that vanishes or changes after
its questions is skipped with the reason `it no longer exists` or `its files changed since its plan`.

`cache stats` reports the rows of an analyzer whose program is not installed as
version unknown, and `cache prune` keeps those rows.

Each imported FLAC file loses the bytes outside its FLAC stream, so that the
library file is a pure FLAC file: the ID3v2 tags before the stream and the tags
after it that the `flac` check skips. `import` does this to the library copy after
beets copies it and before beets writes its tags. It writes the stream, with its
metadata blocks and audio frames unchanged, to a new file in the album folder and
replaces the library copy with it only when the new file's STREAMINFO block equals
the original's, `flac -t` passes the new file, and, when the STREAMINFO MD5 is
unset, ffmpeg decodes both files to PCM with the same SHA-256. Otherwise the copy
keeps the tags, and `import` prints `kept TAGS in PATH: REASON`; with `-v`, it
prints `removed TAGS from PATH` for each file that lost them. The import journal
records the new file's path before the file exists, so the rollback of an
interrupted import deletes it.

Writing tags gives each imported file a new SHA-256, so `import` copies the
`stream`, `audio`, and `flac` measurements of each source file to its imported
file, and the next `check` or `share sync` does not decode the file again. A file
that lost the tags outside its FLAC stream gets only the `stream` measurement,
because those tags can change what the decode and `flac -t` report. That run
measures the imported file's `content` and `malware` again, because the
description that `file` prints can name the ID3 version, and no malware scan has
read the new bytes.

When `import.share_on_import` is `true`, an `import` that imports at least one
album shares the albums that it imported in every share target after its
summary, in configuration order, within the lock that the import takes. Each
target prints `share TARGET: the imported albums`, then checks and links each
imported album that its rules select, and removes the links of each album that
the import replaced, with their entries in the link record of a `hardlink`
target. The links of a replaced album stay when the folder of another library
album holds or lies in its folder, and when the imported album at its path fails
a check. The step removes no other link, and reports nothing about the target's
other albums or about its rules that select no album, except one line that
counts the other albums of the rules that the target does not share yet and
names `share sync TARGET`, which shares them. An imported album
that fails a check is skipped with a warning; a target without a rules file, or
with a file at the path of an imported album's link, fails. Either leaves the
import in place; the next target is shared, and the command exits with code 1.
`--dry-run`, an import of no album, and an import that Ctrl+C stopped share
nothing. Settling an interrupted import that completes its album runs the same
step for that album and for the album that it replaced.

`import`, except with `--dry-run`, `share add|remove|sync`, and `cache prune|clear`
take an exclusive lock, and first settle any import that a crash or a signal
interrupted; `import` takes it after its plans and before its questions, and the
web app's import lane takes it for each album it imports. A first
Ctrl+C finishes the release or the album in progress and imports nothing more; a
second one rolls the album in progress back.

### Manual releases

A release that no source has is described by hand. The answer `m` to the question of
`import --identify` writes a TOML sheet for the release to a new file in
`~/.local/state/beets-manager/import/`, prints its path, and waits for Enter, as the
import sheet does. The first sheet of a release is filled in from the tags of its
audio files, with each file's name as the title of a file without one; a release
described before starts from its stored sheet. After Enter, the command reads the
sheet; when it is not valid, the command writes one `# ERROR:` comment per problem
at the top and waits for Enter again, and `q` then Enter imports nothing.

A valid sheet sets `albumartist`, `album`, and `year`, and each track's `disc`,
`number`, and `title`, with text that is not empty, years from 1860 to the next
year, each disc and number once, and one track per audio file of the release. The
other keys are optional: a key that is absent or empty, such as `label = ""`,
leaves its field unset, which clears the value that the files' tags had, and its
tag is not written. A track without an `artist` gets `albumartist`. A filled-in
sheet lists every key, empty when no tag gave it a value. This sheet has every
key:

```toml
albumartist = "Steve Reich"
album = "Drumming"
year = 1987
original_year = 1971
label = "Nonesuch"
catalognum = "79170-2"
albumtype = "album"
media = "CD"
source = "https://example.org/drumming" # a link to the release, or a note

[[tracks]]
disc = 1
number = 1 # the track's number on its disc
title = "Part I"

[[tracks]]
disc = 1
number = 2
title = "Part II"
artist = "Steve Reich and Musicians"
```

A self-released tape needs only the required keys:

```toml
albumartist = "Steve Reich"
album = "Drumming"
year = 1987

[[tracks]]
disc = 1
number = 1
title = "Part I"
```

The command stores the valid sheet in `~/.local/state/beets-manager/manual/ID.toml`
and keeps it there after the import. `ID` is `manual-` and the SHA-256, in hex, of
the sorted SHA-256 digests of the release's audio files, so that it depends on the
audio alone: describing the release again rewrites the same file. The command then
matches the release against its description, at any similarity, as `import --id`
does, and its completeness compares the files with the sheet's tracks.

The album gets the album field `manual_id`, set to the ID, which finds a later
import of the same release; the library keeps the ID in that field only, and
[Tags](#tags) describes the tags of its files. Each file gets the sheet's `source`,
when set, as the tag SOURCE, and a source that is an http or https URL also as the
tag URL.
`--id manual-HEX` matches a release against its stored sheet.

### Rematching library albums

`beets-manager rematch [QUERY] [--keep QUERY] [--dry-run]` gives each library album
that the first query selects, every album without one, the field `sided`, as
`import` does, from the releases of its release group. A MusicBrainz album names its
group in `mb_releasegroupid`; for an album of another source, the source is asked
for the album's release, which names its group. An album whose release has sides,
by the `media` of its items, and whose group has releases without sides, is matched
against at most `lookup.group_release_limit` of those releases, in the order that
[Metadata sources](#metadata-sources) gives, unless `--keep` selects it. The files
are scored as a download's are: the scored copies of the items lack the fields of
their release, such as its IDs, label, catalogue number, media, disc, and year.

The best release replaces the album's release when it fits at the similarity that
`import` requires, every file matches a track, every track matches a file, and the
tracks keep their order. The album and its items get that release's metadata and
the fields of its source's imports, and keep `category`, `genres`, `missing`, and
`missing_note`. Otherwise the album keeps its release, and the command lists it with
the reason as `review ARTIST - ALBUM: FOLDER: REASON`; the album still gets `sided`.
An album whose group the source cannot list gets no `sided` and is listed for
review as well.

`--id ID` rematches the one album that the query selects, and rejects `--keep`. ID
names a release, or a release group as [Metadata sources](#metadata-sources)
describes, such as the Discogs master `m622000`; a group's releases are scored in
the order that `import` scores them, those with sides included. The best release
replaces the album's release at any similarity when it keeps the track listing, and
the album gets `sided` from that release's group. When the album's source changes,
the album loses the ID fields of its old source, such as `discogs_albumid`.

The command then writes the tags of each rematched album's files and moves each
file whose path changes, such as `A1 Seventeen.flac` to `01 Seventeen.flac`, and
the album's art. It prints each changed album with its `sided` change, its release
change and the new release's similarity, and each move; then a summary, and, when
files moved, the `share sync` command of each share target, whose links name the
old paths. `--dry-run` makes every change in a copy of the library and none in the
library or its files. The command takes the exclusive lock unless `--dry-run` is
given, and exits with code 1 when an album is listed for review.

### Tags

beets fills its MusicBrainz ID fields from the IDs of every candidate, whatever its
source: a Discogs release ID is stored as `mb_albumid` and written as
MUSICBRAINZ_ALBUMID. Only a release from MusicBrainz keeps them. An import of a
release from Discogs or the manual source empties the MusicBrainz ID fields of
the album and its items, `mb_albumid`, `mb_albumartistid`, `mb_albumartistids`,
`mb_artistid`, `mb_artistids`, `mb_releasegroupid`, `mb_releasetrackid`,
`mb_trackid`, and `mb_workid`, and its files get no MUSICBRAINZ\_ tag: beets-manager
deletes each such tag when it writes the file, MUSICBRAINZ_ALBUMTYPE,
MUSICBRAINZ_ALBUMSTATUS, and MUSICBRAINZ_ALBUMCOMMENT included. Their files get
the album type as RELEASETYPE and the release status as RELEASESTATUS alone.

A Discogs release keeps its IDs in the fields that beets' Discogs source fills,
which the files get as tags:

| Field              | Tag                |
| ------------------ | ------------------ |
| `discogs_albumid`  | DISCOGS_RELEASE_ID |
| `discogs_artistid` | DISCOGS_ARTIST_ID  |
| `discogs_labelid`  | DISCOGS_LABEL_ID   |

An import that finds the library album of a release reads the field of the
release's source: `mb_albumid`, `discogs_albumid`, or `manual_id`. `beet mbsync`
skips an album whose `mb_albumid` is empty, so it refreshes no Discogs or manual
album. The system `beet` writes the fields without these rules: `beet write` writes
the MusicBrainz ID tags of a non-MusicBrainz album again, empty, and
MUSICBRAINZ_ALBUMTYPE, MUSICBRAINZ_ALBUMSTATUS, and MUSICBRAINZ_ALBUMCOMMENT with
their values, and leaves the DISCOGS, SOURCE, and URL tags as they are.

`beets-manager write [QUERY] [--dry-run]` applies these rules to the library albums
that the beets query QUERY selects, every album without one. A Discogs album
first gets each empty Discogs ID field from the MusicBrainz field that beets
filled, `discogs_albumid` from `mb_albumid` and `discogs_artistid` from
`mb_albumartistid`; then an album of a source other than MusicBrainz gets empty
MusicBrainz ID fields. An album's source is its `data_source` field, MusicBrainz
when unset, as `beet mbsync` reads it; an album of an unregistered source stays as
it is. Then each
file whose tags would change is written; its audio stays as it is. `--dry-run`
prints each album that would change, with each field change and the tag changes
of each file, and changes nothing. Its lines read, in part:

```text
Steve Reich - Drumming: /home/me/music/Steve Reich/Drumming
  set discogs_albumid: (empty) -> 123
  set mb_albumid: 123 -> (empty)
  01 Part I.flac
    DISCOGS_RELEASE_ID: (absent) -> 123
    MUSICBRAINZ_ALBUMID: 123 -> (absent)
```

The dry run reads the tags that beets and beets-manager write; the write listeners
of other beets plugins run only when a file is written. A run that writes takes the
exclusive lock, prints those lines under `-v`, and prints the number of files
written and of albums unchanged; a second run writes nothing. A file that it
cannot read or write is named in a warning, and the command exits with code 1.

## Sharing

A share target is a named folder that receives the albums its rules select. The
defaults define one target, `soulseek`, whose `root` is `~/soulseek/share` and whose
`links` are `symlink`; each `[share.targets.NAME]` table of the configuration adds a
target or changes one. A target's name starts with a letter or digit and contains
only letters, digits, `_`, and `-`.

Each target has its own rules file. `share add TARGET` stores one rule and
`share remove TARGET` removes each rule equal to the one given; both then sync the
target unless `--no-sync` is given. `share list TARGET` prints each rule and the
albums it selects, and `share sync TARGET` makes the target's root equal the albums
that its rules select, minus those that a rule with `--exclude` selects. Each
subcommand takes the options that `beets-manager share COMMAND --help` lists. A
target that the configuration does not define stops the command with exit code 2,
and the completion script completes the names of the configured targets.

A sync first runs every check on the albums that the target does not yet share.
An album with a file that fails a check is skipped with a warning and keeps the
links it has; every other album is shared, and the sync exits with code 1 when it
skipped an album. A failure that the album's `check_overrides` field records,
or that `--skip-check GLOB` overrides, does not skip the album, and a `malware`
failure always skips it, as [Check overrides](#check-overrides) describes. Each album appears in the root at its path in the library
directory. `--dry-run` prints the changes and runs no checks.
A `symlink` target holds one symlink per album folder. A `hardlink` target holds
folders that mirror each album's folders, with one hard link per regular file:

- The root and the library directory must be on one file system, because a hard
  link cannot cross file systems. Every sync compares the two, and fails before
  any change when they differ.
- Tags written in place keep a link valid, because the link and the library file
  are one file.
- A library file replaced by a new file, such as one that an album replacement
  writes, is linked again by the next sync.
- Removing an album's rule, or the album from the library, removes its links on
  the next sync, and then each folder that the removal leaves empty.

The link record of a `hardlink` target lists each link that the target created,
with its inode, and is updated after each change. The sync changes only a regular
file that the record lists with that file's current inode and that is on the
library's file system at the time of the sync. Any other file stays as it is, and
such a file at the path of a wanted link stops the sync with exit code 1. A listed
link that no longer exists is removed from the record on the next sync. A
`symlink` target changes only symlinks.

### Devices

A target's `[share.targets.NAME.device]` table names an Android device that holds
a copy of the target's root, and that Syncthing-Fork on the device also keeps
equal to the root through a Syncthing folder of this computer. When the device is
attached over USB, `share sync`, `share add`, and `share remove` copy the root to
it after they change the links; the share step of `import` does not. When it is
not attached, they change the links only and print that it is not attached.

| Key                 | Value                                                                                                                                      |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `model`             | the model that `adb devices -l` lists, such as `FiiO_M21`                                                                                  |
| `path`              | the folder on the device that holds the copy and that Syncthing-Fork syncs, such as `/storage/external_sd/Music`                           |
| `syncthing_folder`  | the ID of the Syncthing folder of this computer that sends the root                                                                        |
| `syncthing_device`  | the device ID of the device in this computer's Syncthing                                                                                   |
| `syncthing_package` | the Android package of Syncthing-Fork, `com.github.catfriend1.syncthingandroid`                                                            |
| `syncthing_config`  | the `config.xml` of this computer's Syncthing, such as `~/.local/state/syncthing/config.xml`; the GUI address and API key are read from it |

The copy needs `adb`, USB debugging that the device allows for this computer, a
Syncthing GUI over plain HTTP on this computer, and, in Syncthing-Fork on the
device, **Settings > Behaviour > Service Control by Broadcast** turned on. That
setting lets the copy stop Syncthing on the device and let it run again; without
it, the copy fails at step 2.

The copy runs these steps within the lock that the sync holds:

1. It scans the folder in this computer's Syncthing and waits for the scan to end.
2. It sends Syncthing-Fork the STOP broadcast and waits until Syncthing on the
   device has stopped. Syncthing that still runs after 30 seconds fails the copy.
3. It makes the device's folder equal the root: it removes each file and folder
   that the root does not have, then copies each file that the device lacks or
   whose size or modification time differs, by one second or more. `adb push`
   keeps a file's modification time to the second, and Syncthing on Android
   accepts a difference of up to two seconds as the same file.
4. It lists the device's folder again and repeats step 3 once for any difference.
   A difference that remains fails the copy.
5. It sends the FOLLOW broadcast, so that Syncthing on the device runs under its
   run conditions again.
6. It waits, without a time limit, until this computer's Syncthing reports that
   the device has every file and deletion of the folder, and prints the progress
   meanwhile. Syncthing on the device must reach this computer over the network.

Syncthing on the device hashes each copied file before it accepts the file as the
version of this computer, and until then it treats the file as a local change. A
change of that file in the root would then make the device keep its copy as a
conflict copy, a duplicate in the player's library. Step 6 holds the lock until
the device has accepted every file, so no import or sync changes the root before.

The device's folder holds the root and nothing else. The copy removes every other
file in it, such as Syncthing's temporary files, its conflict copies, and
`.stversions`, and keeps `.stfolder`, `.stignore`, and `.thumbnails` at its top.
Paths of the root that differ only in case stop the copy before step 3, because
the device's file system stores them as one path. A failure after step 2, and
Ctrl+C at any later step, leave Syncthing on the device stopped, so that it cannot
turn a file that differs from this computer's into a conflict copy; the next copy
runs every step again and lets it run. The command then exits with code 1, or
130 after Ctrl+C. `--dry-run` prints the device's changes against the root as it
is before the sync, and changes nothing on the device or in either Syncthing.

## Check overrides

`import --skip-check` and `share add|remove|sync --skip-check GLOB` override
failing checks. `import --skip-check` overrides the failures of the checks that
it skips; `share --skip-check GLOB`, which is repeatable, runs every check and
overrides each failure, of any check but `malware`, of a file whose absolute
path the glob matches. Each check whose failures a command overrides in an album needs a
justification. On a terminal, the command prints the album's folder and asks
once per check, with a suggestion built from the failures:

```text
  justification [transcode: 37 dB drop at 18 kHz on 6 of 8 files]:
```

Enter accepts the suggestion, typed text replaces it, and an answer of only
whitespace is asked again. `--reason TEXT` justifies every override of the run
and asks nothing; runs of whitespace in it become one space, and an empty TEXT
stops the command with exit code 2. A `share` command that overrides without a
terminal on standard input needs `--reason`, and stops with exit code 2 without
it; `import` needs a terminal in any case.

A `malware` finding cannot be overridden. `import --skip-check`, `share --skip-check GLOB`, and a line of `check_overrides` that names `malware` accept
no `malware` failure, and no command asks for its justification. The failure
fails its release or album and ends with `(cannot be overridden)`, and the
hint after a skipped album suggests `--skip-check` only for the failures that
an override accepts. A `share`
command whose globs match only `malware` failures stops with exit code 2, before
any link changes, and names each matched file.

When the override takes effect, after `import` imports the album or after a
sync changes the links, the command appends one line per failing file to the
album's flexible field `check_overrides` in the beets library, within the lock
that it holds. `beet ls -a -f '$check_overrides' QUERY` prints the field. A
line reads:

```text
2026-12-09 transcode 01 Kobold Moon.flac: 37 dB drop at 18 kHz. Justification: exact CD rip; audio checksums match rip log; 18 kHz cutoff is on the disc. [flac-md5 9e10...]
```

The line holds the date of the run, the check, the file's path in the album
folder, the failure, the justification, and the file's key in brackets. The key
names the file's audio apart from its tags, so that a rewrite of the tags, such
as the one that `import` makes, keeps the override, and a new audio stream, such
as another rip, does not:

| Key              | When                                                                                                                                                                                  |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `flac-md5 HEX`   | a FLAC file whose STREAMINFO block, after any ID3v2 tags, sets the MD5 of its decoded samples                                                                                         |
| `pcm-sha256 HEX` | any other file that ffmpeg decodes: the SHA-256 of the mono float32 PCM that the `transcode` check reads, or of every audio stream that ffmpeg's `hash` muxer reads for a lossy codec |
| `sha256 HEX`     | a file without either, such as an image or a file that ffmpeg cannot decode: the SHA-256 of the file's content, which a rewrite of its tags changes                                   |

The audio measurement computes the key during the decode that the `decode` and
`transcode` checks already run, and the measurement cache keeps it, so no file
is decoded twice. A file whose `content` check fails is not decoded, so its key
is the SHA-256 of its content. A `pcm-sha256` key comes from ffmpeg's decoding,
and a new ffmpeg version measures each file again, so the key may change with
the version; the override then counts as a new failure. The field is one record that a person reads and
that beets-manager matches: a later check of the album by `share sync` or
`audit` reports a failure as `overridden`, and passes it, when a line of the
field names that check and path after its date and ends with the file's current
key. A file whose key changed fails again until a new override records it. The
check summary counts the overridden failures, and the sync summary counts the
overrides that it recorded.

## Web app

These steps start the web app:

1. Set `web.folder` in config.toml to the folder of the downloads (see
   [Configuration](#configuration)).
2. Run `beets-manager serve`, or install the systemd user unit at the end of this
   section and run `loginctl enable-linger`.
3. Open `http://127.0.0.1:8338/`, or the port that `web.port` sets. To open it at
   `http://beets-manager/` (the name that `web.host` sets), map that name to
   `127.0.0.1` in `/etc/hosts` and run a reverse proxy on 127.0.0.1 port 80 that
   forwards it to `127.0.0.1:8338` and keeps the request's `Host` header. To open
   it below a path, such as `http://beets-manager/beets/`, the proxy also removes
   the path from each request and sends it in the `X-Forwarded-Prefix` header,
   such as `X-Forwarded-Prefix: /beets`.
4. To run the build of a branch, install it with
   `uv tool install --python 3.14 --reinstall git+https://github.com/exbotanical/beets-manager@BRANCH`
   and start `serve` again.

`beets-manager serve` serves a web app that imports the releases of `web.folder`
as `import` does, with the questions of `import` asked on its pages. The server
listens on 127.0.0.1 only and has no authentication: any process and any account
on the computer can use it. It refuses a request whose `Host` is not `127.0.0.1`,
`localhost`, or `web.host` with 400; a `POST`, `PUT`, `PATCH`, or `DELETE` whose
`Origin` is not the app's own, `http://127.0.0.1:PORT`, `http://localhost:PORT`,
`http://HOST:PORT`, or `http://HOST` (port 80, for the proxy), with 403;
and such a request whose body is not `application/json` with 415. Each page has
a base element at the path of `X-Forwarded-Prefix`, against which it loads its
assets, its API requests, and its links, when the header is at most 256
characters of path segments, each a `/` followed by letters, digits, `.`, `_`,
`~`, or `-`, but not `.` or `..` alone, with no `/` at the end; otherwise the base
is `/`. The server sends no redirect. No response
allows another origin (no CORS headers), and every response carries a content
security policy that runs only the app's own scripts and applies only the app's own
style sheets. The served markup has no `<style>` element and no `style` attribute,
and the policy refuses an inline `<style>` element; the scripts set element styles
through the CSSOM, which the policy permits. Names, tag values, and path
segments are shown as text, never as markup. A name that is not UTF-8 shows each
byte that is not UTF-8 as its cp1252 character, and the five bytes that cp1252
leaves undefined, 0x81, 0x8D, 0x8F, 0x90, and 0x9D, as U+FFFD; a not UTF-8 badge
beside it shows the name's bytes on hover. The app names each release by the
SHA-256 of its path.

The home view is one table of the folders of `web.folder`; listing them runs
nothing, and `paths.ignore` leaves folders out. A folder with a job shows the job's
state. A folder without one shows the state of its cached plan, which `status`
prints as accepted, pending, stale, or failed and the table labels checked, not
checked, changed, or check failed; a rejected or skipped folder keeps its label.
Until the queue has loaded, the state of a folder that can be queued shows as a
placeholder, because the folder may have a job. A text filter narrows the table; the checkboxes and a
shift-click that selects a range select rows, whatever their jobs do, and the
header's checkbox selects every row that matches the filter, or clears them once all
are selected; it is mixed while some of them are selected.
Queue selected and Queue all add a job to the import queue for each chosen folder
that has no job in it yet, and stay disabled until the queue has loaded. A folder
whose job has not ended is skipped, and one whose job ended can be queued again; the
page counts the folders queued and skipped, and lists the skipped ones behind a
disclosure. A command that the state of some jobs refuses, such as an import of a
release that is not ready, counts those releases and lists them the same way. A
click on a name of a folder without a live job opens the folder's detail, which
reads the cache and runs nothing: its state,
its cached checks with their findings, its cached match and library folder, and its
files by disc folder with each one's kind and size; an importable folder offers
Import this folder. A job's detail lists the same files. A rejected or skipped
folder has a disabled checkbox and its reason, in a collapsed Not importable group
below the table. In the table, a name takes one line and a reason at most two, the
first two checks that stop the release, with a count of the others; a cut name or
line ends in an ellipsis. In a detail, each line of the reason banner, each check's
detail, and each finding's message take at most two lines, and its path and name
break at any character. Hovering or focusing a cut text, or the count, shows the
full text in a tooltip. Buttons keep the width of their labels, which never wrap.
Each button of the toolbar stays shown; while it cannot act, it is disabled and its
description says why. The toolbar and the selection's bar are each one tab stop,
and the left and right arrow keys move between their enabled buttons. Queue selected,
Review selected, Import N into library, and Queue this folder show their names; every
other action is an icon whose name shows in a tooltip on hover and on focus, as the
keys of each shortcut do.

The pages use the theme and the mode that
[Appearance and themes](#appearance-and-themes) describes. Each row shows the
release's cover: the first image file of the release folder, by the names `cover`,
`folder`, and `front`, then any other name, whose content is a JPEG, PNG, or WebP image. The server names it by the
release ID alone, reads no file outside the release folder, sends the type that the
content shows, and refuses other origins' pages. Keys: `/` filters; `j` and `k`
move; `x` selects; Shift+X selects the range; Enter opens the detail beside the
table; Esc closes it; Shift+A, `i`, and Shift+I are the header's checkbox, Import
selected, and Import all. The fonts are Geist, Geist Mono, Geist Pixel, and
Newsreader under the SIL Open Font License; the licences are in
`web/public/licenses/`.

The queue keeps each job until Clear finished removes the ended ones. Up to
`resources.workers` jobs plan at once, and their checks share `resources.workers`
file slots; one lookup runs at a time, because beets' metadata sources and the
matcher are shared by the process; one album imports at a time, in the order in
which the jobs were submitted. Each row of a folder with a job shows the job's
state: queued, with its place among the queued jobs; hashing, checking, or scanning
for malware, with the percent of its own files done; looking up, which includes
the wait for the lookup of another job; preparing; ready, failed, or unidentified;
import queued, with its place in the import lane; importing, with the percent of
its files written; and imported, skipped, error, or cancelled, with the reason. A
row fills in as its job is planned, and a click on its name opens its detail,
which follows the job. The detail lists the release's checks, one row per component
of its plan with its outcome, its label above its name, and a one-line detail:
failures first, then overrides, warnings, and the components that were blocked or
not run. A detail states its facts: a file name in code style, a count, a cutoff in kHz,
a failed match's similarity in a badge beside the threshold, and an incomplete
release's tracks that have no file, by disc and number, under the count present. The
passed components fold into one row that expands, and a row with findings expands to
list each file's path, severity, and message in columns. A row's reason, and the
banner of a detail, give one line for each check that stops the release, with its
label and facts; a blocked check names the check that blocks it. A job that ended
skipped or in an error gives its reason in its row and in its detail, such as the
library album of which beets skipped the import as a duplicate. Ready lists the release's match, the
library folder it gets, the other candidates, and a category and a genre picker
that start with the proposals and name their sources. The genre picker offers the
known genres, the library's genres, and the genres added in the queue, each once
as genres match and without the denied genres; a genre that names a category
offers Set category. The chosen genres are in the order in which the import
applies them; dragging a chip by its name, its earlier and later buttons, or
Alt+Up and Alt+Down on it move a genre. Each change of the category, the genres, or
Replace shows at once and reaches the server in the order it was made. The
category picker offers the known categories and the library's, and takes any typed
category for the queue alone. Replace, beside
the album that the release replaces, is unchecked until it is checked, as
`replace it? [y/N]` defaults to no. While a job is in review, each candidate, the
best one included, offers Use this release, which matches the release against that
release at any similarity, as `import --identify` does.
Unidentified lists each release whose plan fails only because no release fits it,
as `import --identify` asks about, with a field for a release or release group ID
or URL and, when beets loaded the manual source, a sheet that describes the release
as `m` does. Failed lists every other release with its reason; a failing check that
an override accepts has a switch and a justification in its row, which the
suggestion fills in, and a failed completeness has an Import incomplete switch.
A `malware`, `content`, or `library` failure shows its reason only. An override
applies to its release and its check alone, as `--skip-check` with that
justification would, and the import records it in `check_overrides`. A release that
is ready before an override keeps its category, genres, and Replace choices; one
that becomes ready gets the proposals. A command changes its jobs alone.
Each check of a job in review has a re-run button, and the checks have Re-run all
checks: the job reads its folder again, so that a file added or removed counts, and
plans again, running that check, or every check, and each check that depends on it
whatever is cached; it then returns to review. A folder's detail offers Queue and
re-run all checks, which queues it with every check run again.

Show all changes lists, for each file of a ready release, its library path and its
tag changes, each row added, removed, or changed, with the changed characters
marked. Each file's changes start collapsed; Expand all opens every file, and,
once every file is open, the button reads Collapse all and closes them. The tags
are in a section headed as written to the files, in one of two
views: the normalized view, the default, names each tag by its beets field, such
as `genres` and `title`, the names that path formats and queries use; the raw view
names each by its format's key, such as TCON in ID3, ©gen in MP4, and GENRE in
Vorbis comments. The `genres` row and the raw genre row follow the chosen genres.
The section also lists the tags outside a FLAC stream that the import removes from
its copy. A separate section, Library fields (beets only, not written to files),
lists the fields that the import stores in the library. Show all changes also lists
the images that the import renames, as pairs, the images it moves into the album
folder, the files it deletes, and the album that it replaces, with where that
album's folder moves or that it stays because other library tracks lie in it.

beets computes each destination: it selects a format from `paths` for the release's
files and renders it with every field that the import sets, the chosen category
and genres included. Each `/`-separated segment of the format shows as the text
that beets renders, or, while a field or a function that the segment names is
unknown, as its template text; before a release's lookup, every segment of the
`default` format shows as template text. A segment with a function call that
contains `/` shows as template text, because the function can emit a separator,
and so does every segment when the rendered path has another number of segments
than the format. A change of category or genres renders the path again, without a
lookup. A taken path gets the name that beets gives it against the files present
during the review; a folder that two ready releases of the queue share is marked, because
the import settles the names. Other plugins' import and write listeners are not
previewed.

Selecting rows shows a bar with the selection's count, Edit N selected, Select
all matching, and Clear. Two or more selected releases in review open the bulk
editor in place of the detail, until a click on a name or Enter on a row opens
that row's detail; Edit N selected opens the editor again. The editor lists the
selected releases; a category picker that shows the
category they share, or Mixed with the count of categories; each genre of the
selected releases as a checkbox that is checked when all have it and mixed when
some do, with its count, which adds the genre to every release that lacks it or,
when checked, removes it from all; a genre picker that adds genres to all, after
their own genres and in the order they are added; Replace as the same checkbox; and
each failed check with the count of
releases it failed, an override with one justification, which the suggestion fills
in, or, for a check that takes none, the releases it failed. The category, genres,
and Replace change the selected releases that are ready. Apply sends the
listed pending changes as one batch; when one release refuses it, such as an
override of a check that it passes, no release changes. Undo restores each release
of the last batch as it was before it; it is offered until the next batch,
override, identification, or choice.

The queue lists each job's state and summary; the page fetches a job's release,
with its checks and its changes, when its detail, the review, or the bulk editor
shows it, and keeps it until the job's revision changes. The server keeps each
folder's row until the folder's files, its cached results, or the settings change.
The folders, the queue, a job's release, and a cover carry an ETag, and the browser
asks for each again with If-None-Match, so a reload of an unchanged page receives
304 responses without a body.

The detail and the bulk editor are beside the table on a viewport wider than
1100 px, and a sheet over the table's right side on a narrower one, which leaves
the table's keys and clicks to the table. An opened detail takes the focus on its
heading, its row is marked, and Esc or Close returns the focus to the row's name.
Each state in the table and in the detail, and each check's status, explains
itself in a tooltip on hover and on focus: what the state means, the failure of
the first failed check, or where a ready release goes and which album it
replaces.

Review selected opens the review of the selected releases in review: each ready
release with its category, genres in their order, replacement, and overrides, then
the selected releases that are not ready. Import N releases adds the ready ones to
the import lane and changes no other job; it can be pressed for any selection, at
any time, while other jobs plan. Cancel selected and Cancel all cancel the jobs
that have not begun importing: a planning job stops after the file or component in
progress and keeps the results that its checks cached, and Cancel all also empties
the import lane. The album that is importing finishes, because an album's import
is one transaction. For each album, the import lane takes the lock, settles
interrupted imports, and admits the plan again as `import` does, so that a release
that changed or vanished since its plan, such as one that `import --apply` imported
meanwhile, is skipped. While another process holds the lock, the job stays import
queued and says that the library is locked by another beets-manager import;
`import --apply` refuses to start while the lane holds it. `import` and the web app
share the cached plans, which each writes to a new file and renames into place, and
the journals. Stopping the server finishes the album that is importing and cancels
every other job, as SIGTERM stops `import`. After each import, each genre added in
the queue that the imported album carries is added to `vocabulary.known_genres`: to
the file that it names, or to its list in config.toml, which a missing key creates.

Settings edits config.toml, or the file that `--config` names, field by field
from its schema; a save writes only the changed keys, through tomlkit, so the
file keeps its comments and formatting, and a symlink to it stays a link to the
file it names. A save that fails validation writes nothing, and the file has mode
0600 after a save. A save is refused when a table that it edits is written in
parts that other tables separate; the refusal names the table. A refused save
lists its errors in the save bar, shows each validation error at its key, and
counts the errors of each card in its header. A save that
changes `[beets]` or `[lookup]` restarts the server and is refused while a job of
the queue has not ended. Add the library's genres to known genres adds the genre spellings of the
library's albums that are not denied to `vocabulary.known_genres`; known
categories are edited only in Settings.

Each table is a card that collapses, with its tables as sections inside it; each
key shows its label, its TOML key, its help, which the schema of config.toml
describes, and whether its value is the default,
set in config.toml, or unsaved. A card that is collapsed stays collapsed in that
browser: the collapsed cards are stored in the browser's local storage under
`beets-manager.settings-collapsed`. The save bar counts the unsaved changes;
Discard drops them, Undo drops one, and Reset removes a key from config.toml at the
next save, so that its default applies.

To run the server at login and keep it running without a session, install a
systemd user unit that runs `%h/.local/bin/beets-manager serve` with
`Restart=on-failure`, and run `loginctl enable-linger`.

## Appearance and themes

The web app draws its pages with one theme in one of two appearances, light and
dark. The built-in theme has the ID `default`; each custom theme is a TOML file in
the themes folder.

### Theme files

A custom theme is the file `ID.toml` in the themes folder. Its ID is the file name
without `.toml`: lowercase letters, digits, `_`, and `-`, starting with a letter or
a digit. The ID `default` belongs to the built-in theme. The file has these keys:

| Key       | Value                                                                     |
| --------- | ------------------------------------------------------------------------- |
| `name`    | The name that Settings shows; required, a string that is not empty        |
| `[light]` | The colours of the light appearance                                       |
| `[dark]`  | The colours of the dark appearance                                        |
| `[style]` | The fonts, the corner radii, and the case and spacing of labels; optional |

A theme needs `[light]`, `[dark]`, or both. A theme with both uses the table of the
mode's appearance. A theme with one table uses it in every mode, and the browser
draws its own controls, such as scrollbars, in that table's appearance.

Each colour is a CSS colour: `#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, `rgb()`,
`hsl()`, or `oklch()`, whose three components are separated by spaces or by commas,
with an optional alpha. Each key sets the CSS custom property `--` and the key with
each `_` replaced by `-`: `surface_2` sets `--surface-2`.

Each appearance table must set these colours:

| Key            | What it colours                                                                       |
| -------------- | ------------------------------------------------------------------------------------- |
| `bg`           | The page, and the filter, picker, and list fields                                     |
| `surface`      | Panels, cards, and the table                                                          |
| `surface_2`    | Buttons, a hovered row, the selection's bar, and the current tab                      |
| `surface_3`    | A hovered button, chips, key hints, and switches                                      |
| `line`         | Borders and the lines between rows                                                    |
| `line_strong`  | The border of a hovered button, and dashed outlines                                   |
| `text`         | Body text                                                                             |
| `text_2`       | Labels, tabs, and quiet buttons                                                       |
| `text_3`       | Column headings, metadata, and key hints                                              |
| `accent`       | Primary buttons, checked switches and checkboxes, busy lamps, and the open row's edge |
| `accent_text`  | Text and key hints on `accent`                                                        |
| `accent_ink`   | Accent text on a surface, such as the unsaved count                                   |
| `accent_weak`  | A highlighted option, accent tags, and the pulse of a busy lamp                       |
| `ok`           | A passed state's lamp and ok tags                                                     |
| `ok_weak`      | The background of ok tags                                                             |
| `warn`         | A warning state's lamp, warn tags, and the not UTF-8 badge                            |
| `warn_weak`    | The background of warn tags                                                           |
| `danger`       | A failed state and check, its lamp, errors, and danger tags                           |
| `danger_weak`  | The background of danger tags                                                         |
| `focus`        | The outline of the focused control                                                    |
| `shadow`       | The shadows of tooltips, lists of options, dialogs, and the save bar                  |
| `control_line` | The border of a form control; beets-manager draws nothing with it, and requires it    |

Each appearance table may set these colours; each that it omits takes the value of
the colour in the second column:

| Key           | Omitted, it is | What it colours                                  |
| ------------- | -------------- | ------------------------------------------------ |
| `add_bg`      | `ok_weak`      | An added row of Show all changes                 |
| `add_ink`     | `ok`           | The text of an added row                         |
| `del_bg`      | `danger_weak`  | A removed row of Show all changes                |
| `del_ink`     | `danger`       | The text of a removed row                        |
| `chg_bg`      | `warn_weak`    | A changed row of Show all changes                |
| `chg_ink`     | `warn`         | The text of a changed row                        |
| `meter_track` | `surface_3`    | The track of a progress meter                    |
| `meter_fill`  | `accent`       | The filled part of a progress meter              |
| `skeleton`    | `surface_3`    | The placeholders of a view that loads            |
| `skeleton_hi` | `surface_2`    | The highlight that moves across the placeholders |

Each `[style]` key that a theme omits takes the default theme's value:

| Key              | Default                                                     | What it sets                                                      |
| ---------------- | ----------------------------------------------------------- | ----------------------------------------------------------------- |
| `font_sans`      | `'Geist', ui-sans-serif, system-ui, sans-serif`             | The font of the text                                              |
| `font_mono`      | `'Geist Mono', ui-monospace, 'DejaVu Sans Mono', monospace` | The font of paths, tag values, and keys                           |
| `font_display`   | `var(--font-sans)`                                          | The font of the Settings and review headings                      |
| `font_readout`   | `var(--font-mono)`                                          | The font of the readings of a detail                              |
| `radius_1`       | `7px`                                                       | The corners of controls and tags                                  |
| `radius_2`       | `12px`                                                      | The corners of cards, the save bar, and the review                |
| `label_case`     | `none`                                                      | The `text-transform` of tags, segmented buttons, and check states |
| `label_tracking` | `0`                                                         | The `letter-spacing` of the same text                             |

A font is a CSS font family list: names, quoted or not, separated by commas, or a
`var()` of another font's property, such as `var(--font-sans)`. The web app serves
Geist, Geist Mono, Geist Pixel, and Newsreader Variable; another font must be
installed on the computer that runs the browser. A radius is `0` or a length in
`px`, `rem`, `em`, or `%`. `label_case` is `none`, `capitalize`, `uppercase`,
`lowercase`, `full-width`, `full-size-kana`, or `math-auto`. `label_tracking` is
`normal`, `0`, or a length in `px`, `rem`, or `em`.

A key of `[light]` or `[dark]` that the tables above do not name is ignored,
whatever its value, and Settings lists it as a warning on the theme, so that a theme
file may carry further colours and a misspelt key still shows.

A theme is invalid when its file is not UTF-8 or not TOML, its file name is not an
ID or is `default.toml`, it has no `name` or neither appearance table, a table lacks
a required colour, a value of a named key is not of its form, or it has a top-level
key, a table, or a `[style]` key that this section does not name. Settings lists an
invalid theme, disabled, with each reason, and the web app never applies it.

### Choosing a theme

Two keys of config.toml set the themes:

- `[appearance] theme`, default `"default"`: the ID of the theme that applies while
  the selection file names none.
- `[appearance] themes_dir`, default `$XDG_CONFIG_HOME/beets-manager/themes`
  (`~/.config/beets-manager/themes` while `XDG_CONFIG_HOME` is unset): the themes
  folder, in which a leading `~/` is the home directory. A missing folder has no
  custom themes.

The selection file, `$XDG_STATE_HOME/beets-manager/appearance.toml`
(`~/.local/state/beets-manager/appearance.toml` while `XDG_STATE_HOME` is unset),
sets the theme and the mode:

```toml
theme = "ID"
mode = "system" # or "light" or "dark"
```

Settings → Appearance writes it at each change of its Mode or Selected theme, and
another program may write it too. A write keeps the file's other keys and comments,
and replaces the file by renaming a temporary file over it. A file that cannot be
read selects nothing, and a key whose value is invalid is read as absent. The file
is in the state directory, so a config.toml kept in version control does not change
when the theme does.

The theme that applies is the selection file's `theme`, or `appearance.theme` when
the file names none; a theme that no file defines, or that is invalid, gives way to
`default`. The mode is the selection file's `mode`, or `system` when the file names
none; `system` follows the operating system's colour preference. Each page reads the
appearance again when its window gains the focus and every 30 seconds, and loads the
theme's stylesheet again when its ETag changes, so that a change of the selection
file or of a theme file reaches an open page without a reload.

### Routes

- `GET /api/appearance` answers the theme that applies, the mode, and each theme,
  the default first:
  `{"theme": "ID", "mode": "system", "themes": [{"id": "default", "name": "Default", "appearances": ["light", "dark"], "valid": true, "error": null, "warnings": []}]}`.
  An invalid theme has `"valid": false`, its reasons in `error`, and no appearances;
  `warnings` lists each ignored key of a valid theme.
- `PUT /api/appearance` with `{"theme": "ID"}`, `{"mode": "dark"}`, or both writes
  them to the selection file and answers as `GET` does. It refuses a theme that no
  file defines, or that is invalid, with 422, and writes nothing.
- `GET /api/appearance/theme.css` answers the theme that applies as CSS custom
  properties: the `[style]` values on `:root`, and the colours of each appearance on
  `:root[data-appearance='light']` and `:root[data-appearance='dark']`. It carries
  `Cache-Control: no-cache` and an ETag, and answers 304 to a request whose
  If-None-Match names the ETag.

### Example theme

This theme, `liner-notes.toml`, sets paper colours, square corners, a serif for
headings, and labels in spaced capitals:

```toml
name = "Liner notes"

[light]
bg = "oklch(0.955 0.014 85)"
surface = "oklch(0.972 0.012 85)"
surface_2 = "oklch(0.935 0.016 85)"
surface_3 = "oklch(0.905 0.02 85)"
line = "oklch(0.85 0.018 80)"
line_strong = "oklch(0.3 0.02 60)"
text = "oklch(0.24 0.02 55)"
text_2 = "oklch(0.4 0.02 55)"
text_3 = "oklch(0.47 0.02 55)"
accent = "oklch(0.45 0.13 262)"
accent_text = "oklch(0.98 0.01 85)"
accent_ink = "oklch(0.43 0.13 262)"
accent_weak = "oklch(0.91 0.03 262)"
ok = "oklch(0.44 0.09 145)"
ok_weak = "oklch(0.92 0.03 140)"
warn = "oklch(0.47 0.1 65)"
warn_weak = "oklch(0.92 0.045 85)"
danger = "oklch(0.47 0.16 27)"
danger_weak = "oklch(0.92 0.035 30)"
focus = "oklch(0.45 0.13 262)"
shadow = "oklch(0.3 0.03 60 / 0.1)"
control_line = "oklch(0.55 0.02 60)"
meter_fill = "oklch(0.3 0.02 60)"

[dark]
bg = "oklch(0.2 0.012 60)"
surface = "oklch(0.225 0.012 60)"
surface_2 = "oklch(0.255 0.013 60)"
surface_3 = "oklch(0.285 0.014 60)"
line = "oklch(0.33 0.012 60)"
line_strong = "oklch(0.8 0.015 85)"
text = "oklch(0.92 0.015 85)"
text_2 = "oklch(0.79 0.015 80)"
text_3 = "oklch(0.71 0.015 80)"
accent = "oklch(0.74 0.1 262)"
accent_text = "oklch(0.18 0.02 262)"
accent_ink = "oklch(0.79 0.09 262)"
accent_weak = "oklch(0.32 0.05 262)"
ok = "oklch(0.79 0.1 145)"
ok_weak = "oklch(0.3 0.04 145)"
warn = "oklch(0.82 0.11 80)"
warn_weak = "oklch(0.31 0.04 80)"
danger = "oklch(0.76 0.12 27)"
danger_weak = "oklch(0.31 0.05 27)"
focus = "oklch(0.79 0.09 262)"
shadow = "oklch(0 0 0 / 0.4)"
control_line = "oklch(0.6 0.015 80)"
meter_fill = "oklch(0.88 0.015 85)"

[style]
font_display = "'Newsreader Variable', 'Iowan Old Style', Georgia, serif"
radius_1 = "0"
radius_2 = "0"
label_case = "uppercase"
label_tracking = "0.12em"
```

## Disc verification

When `check.transcode_disc_verification` is `true`, the default, each release that
fails the `transcode` check is looked up in AccurateRip and in CTDB, the CUETools
database. Each folder of the release with a failing file is one disc, whose audio
files, in name order, hold the disc from the start of its first track to the
lead-out. The disc's TOC comes from the first of these sources that gives one:

1. The "TOC of the extracted CD" table of an EAC or XLD `.log` file in the folder,
   read as UTF-16 or UTF-8 by its byte order mark, else as UTF-8 or Latin-1. Each
   track of the table must end just before the next one starts, so the log of an
   enhanced CD, whose data track follows a gap, gives no TOC.
2. A `.cue` sheet in the folder whose `FILE` lines name each audio file once, by its
   name without the extension. Each track is `AUDIO` and starts at its `INDEX 01`;
   the first starts at the first sector of the first file.
3. The audio files, one track each, when each holds a whole number of CD sectors of
   588 stereo frames.

Logs, or cue sheets, that give different TOCs give none. ffmpeg decodes each file
once to 16-bit stereo PCM, and the TOC of a log must span exactly the decoded
frames. beets-manager then computes the AccurateRip v1 and v2 CRCs and the CTDB CRC
of each track at read offset 0, as CUETools computes them: AccurateRip leaves out
the first 2939 frames of the first track and the last 2940 frames of the last
track, and CTDB leaves out the first 5880 frames of the first track and the last
5880 frames of the last track, plus the disc's length in frames modulo 5880.

AccurateRip confirms a disc when each track's v1 CRC, or each track's v2 CRC,
equals that of an entry with a confidence of at least 2. CTDB confirms a disc when
one of its entries has the disc's TOC, a confidence of at least 2, and each track's
CRC. A confidence of 1 does not count, because that submission can be the rip
itself, and a match at another read offset does not count. A disc is verified when
either database confirms it. When every disc with a failing file is verified, the
release passes the `transcode` check, each of its failures is `overridden`, and
`check`, `import`, and `status -v` print one line per disc:

```text
  discs         transcode failures verified: CTDB 6009623 confidence 5, 16/16 tracks; AccurateRip v2 16/16 tracks, confidence 1
```

`status` prints `verified` as the `transcode` state. `import` asks nothing about
these failures, and records each in `check_overrides`, as
[Check overrides](#check-overrides) describes, with the line's evidence as the
justification.

Otherwise the `transcode` failure stays, and one line names why the first
unverified disc is not verified: it has no TOC, ffmpeg cannot decode a file, a
database has no entry or no confident one, or a database did not answer. The
`transcode` result in the plan cache keeps the verdict, so the next command
decodes nothing and asks neither database; a verdict after a database did not
answer is not kept, so the next command asks again. Each lookup sends the disc's
TOC to `www.accuraterip.com` or `db.cue.tools` over HTTPS, and two AccurateRip
requests start at least 0.5 seconds apart, as CUETools spaces them.

## Files

| What                             | Where                                                |
| -------------------------------- | ---------------------------------------------------- |
| Log, rotated                     | `~/.local/state/beets-manager/log/beets-manager.log` |
| Check results, per release       | `~/.cache/beets-manager/plans/checks/`               |
| Lookup results, per release      | `~/.cache/beets-manager/plans/lookups/`              |
| Import sheets                    | `~/.local/state/beets-manager/import/`               |
| Manual release sheets            | `~/.local/state/beets-manager/manual/`               |
| Journals of imports in progress  | `~/.local/state/beets-manager/journal/`              |
| Lock                             | `~/.local/state/beets-manager/mutate.lock`           |
| Measurement cache                | `~/.cache/beets-manager/checks.sqlite3`              |
| Share rules, per target          | `~/.local/share/beets-manager/share/TARGET.toml`     |
| Link record, per hardlink target | `~/.local/share/beets-manager/share/TARGET.links`    |
| Custom themes                    | `~/.config/beets-manager/themes/ID.toml`             |
| Selected theme and mode          | `~/.local/state/beets-manager/appearance.toml`       |

Each run logs one `perf` record with its timings.

## Exit codes

| Code     | Meaning                                                                                                                                                                                             |
| -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0        | Success; warnings and skipped albums do not count as failures                                                                                                                                       |
| 1        | A check failed, an import or share change failed, the lock is held, or an unexpected error occurred, logged with its traceback                                                                      |
| 2        | A usage, configuration, missing-tool, or beets version error, or an `OSError` that the command does not handle, including one raised before the command starts, such as an unwritable log directory |
| 75       | `serve` stopped to restart after a Settings change to `[beets]` or `[lookup]`                                                                                                                       |
| 130, 143 | Stopped by SIGINT or SIGTERM                                                                                                                                                                        |

## Profiling and stalls

```bash
uv tool install py-spy
py-spy record -o profile.svg -- beets-manager check ~/Music/album
py-spy dump --pid PID
kill -USR1 PID # every thread's stack, on stderr
```

## Development

```bash
uv sync --frozen
uv run pre-commit install    # git hooks, once per clone
uv run beets-manager --help
scripts/check.bash           # runtime reference, lock check, format, lint, types, import contracts, tests, coverage
uv run pytest -m integration # runs the real tools; skips absent ones
uv run pytest --benchmark-only --benchmark-autosave
uv run pytest --benchmark-only --benchmark-compare --benchmark-compare-fail=min:10%
npm --prefix web ci          # the web app's dependencies
npm --prefix web run build   # builds the web app into src/beets_manager/interfaces/web/static
npm --prefix web run dev     # the web app on fixture data: http://127.0.0.1:5173/
npm --prefix web run dev:vite # the Vite dev server alone; proxies /api to the dev API
npm --prefix web run lint
npm --prefix web run format:check
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web exec -- playwright install --with-deps chromium firefox # the browser tests' browsers, after each Playwright update
npm --prefix web run test:e2e # builds the pages, then runs the browser tests on them
```

`npm --prefix web run dev`, or `npm run dev` in `web/`, runs `scripts/dev.bash`, which
serves the web app on fixture data, after `uv sync --frozen`
and `npm --prefix web ci`, on a computer without `beet`, ffmpeg, flac, file, or
ClamAV. `python -m tests.interfaces.web.dev` serves the API on 127.0.0.1:8339, and the Vite
dev server serves the pages on `http://127.0.0.1:5173/`, replaces each edited
module in the open page, and proxies `/api` to the API. Each start builds a new
environment in a temporary directory, which the stop deletes; Ctrl+C stops both
servers. The dev API admits a change from the Vite dev server's origin, which
`serve` refuses. A Settings save that changes `[beets]` or `[lookup]` stops dev
mode, as it restarts `serve`.

The environment has a beets library of three albums with genres and categories,
a config.toml with known genres and known categories, and a download folder that
the home view lists as follows:

| Folder                                                                                                                     | State                                                                                                  |
| -------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `Steve Reich - Drumming`                                                                                                   | Ready; its first file has an ID3v1 tag after its FLAC stream, which the import removes                 |
| `Steve Reich - Music for 18 Musicians`                                                                                     | Ready, with a decode warning                                                                           |
| `Steve Reich - Different Trains`                                                                                           | Ready; replaces the library's album when Replace is checked, keeps two images, and deletes a text file |
| `Terry Riley - In C`                                                                                                       | Failed: one track is missing; Import incomplete makes it Ready                                         |
| `Kraftwerk - Ralf und Florian`                                                                                             | Unidentified; the ID `rel-ralf` identifies it                                                          |
| `Tangerine Dream - Phaedra`                                                                                                | Failed on decode; an override with a justification makes it Ready                                      |
| `Cluster - Zuckerzeit`                                                                                                     | Failed on malware, which no override accepts                                                           |
| `The Hilliard Ensemble [ECM New Series 1385] (2024 Remaster) [24-96 FLAC] {Deluxe Edition, Bonus Tracks} - Perotin Leonin` | Failed on decode, flac, and content, the last with a 300-character description; no source has it       |
| `Caf\xe9 Tacvba - Re`, not UTF-8                                                                                           | Ready; the pages read its name as cp1252                                                               |
| `Caf\xe9 Tacvba - Re (scans)`, not UTF-8                                                                                   | Rejected: it has no audio files                                                                        |
| `Popol Vuh - Hosianna Mantra`                                                                                              | Skipped: its lookup cache file cannot be read                                                          |
| `Untitled`                                                                                                                 | Rejected: it has no files                                                                              |

A folder of `paths.ignore` is in the download folder and not listed. The checks
read recorded tool output, the metadata source answers from a catalog file, and
an import copies the files into the temporary library. In dev mode each recorded
check tool answers after 0.3 s, each lookup after 1 s, and each tag write after
0.5 s, so that the table shows each state of a job. The tests use the same
environment through the `seeded` fixture of `tests/interfaces/web/conftest.py`.

`test:e2e` runs the browser tests of `web/e2e/` with Playwright: every test in
Chromium, and the content security policy tests in Firefox as well. Each test
starts `python -m tests.interfaces.web.e2e`, which builds the environment above with no pace
in a new temporary directory, binds a port of 127.0.0.1 that the system assigns,
and serves the built pages with their content security policy, as `serve` does.
Each test stops its server, which deletes the directory, so the tests share no job
or config.toml and run in parallel. The server also accepts `PUT /e2e/gates`,
which stops each job at the first file of a phase until the test opens the phase's
gate or cancels the job, so a test observes each row state without a fixed wait,
and `GET /e2e/albums`, which lists the library's albums and their genres; the
endpoints are defined in `tests/`, which the wheel does not contain. `--with-deps` also installs
the browsers' system packages on the distributions that Playwright supports:
Debian 12 and 13, and Ubuntu 22.04, 24.04, and 26.04. On another distribution,
`playwright install chromium firefox` installs the browsers only. The tests compare
no screenshots, because a browser renders a page differently on each operating
system and machine. The axe scan of each main view fails on any WCAG 2.0 or 2.1 A
or AA violation.

The web app's TypeScript client is generated from the server's OpenAPI schema,
`web/openapi.json`. After a change to the API, run
`BEETS_MANAGER_UPDATE_OPENAPI=1 uv run pytest tests/interfaces/web/test_openapi.py`, which
writes the schema, and then `npm --prefix web run generate`, which writes
`web/src/api/generated/`; the test fails while the committed schema differs from
the app's.

Before each commit, the hooks of `.pre-commit-config.yaml` end each text file with
one newline, remove trailing whitespace, and run `uv lock`, `ruff check --fix`,
`ruff format`, `tombi format` and `tombi lint` on TOML files, `yamllint` on YAML
files, `mdformat` on Markdown files, `lint-imports`, and, when a file in `web/`
changed, the web app's lint, format check, and type check; a hook that changes a file
stops the commit so that the change can be staged. The commit-msg hook rejects a
message that breaks the Conventional Commits rules of
`@commitlint/config-conventional`, which `[tool.commitizen]` in `pyproject.toml`
encodes.

On each push to `master` and on each pull request against `master`, GitHub Actions
runs `scripts/check.bash` in one job. A second job installs ffmpeg, flac, file, and
ClamAV with its current signatures, then runs the integration tests and the
benchmarks; it compares no baseline, because each run uses a different machine. A
third job runs every hook on every file, except the hooks of the web app, and, on
a pull request that Dependabot did not open, applies the commit-msg rules to each
commit of the pull request. A fourth job runs the web app's lint, format check,
type check, and tests, generates the client again and fails when it differs from
the committed one, and builds the web app. A fifth job builds the pages and runs
the browser tests in Chromium and Firefox; when a test fails, it uploads the HTML
report with each failed test's trace, screenshot, and server log.

Each week, Dependabot opens one pull request that updates the actions, the hook
revisions, the uv dependencies, `uv.lock`, and the npm dependencies of `web/`. The `ruff-pre-commit` hook revision
names the version of the `ruff==` pin of the dev group, and the pull request moves
both together when both releases are published. The `uv-pre-commit` revision
names the uv version of each setup-uv step, which Dependabot does not update; a
pull request that moves that revision must set the same version in the workflow.

beets-manager depends on music-manager-runtime through a git reference to one of
its release tags, `music-manager-runtime @ git+https://github.com/exbotanical/music-manager-runtime@v0.1.1`
in `pyproject.toml`. `scripts/check.bash` fails when that reference names a branch
or a commit, or when `[tool.uv.sources]` replaces it. To upgrade, change the tag and
run `uv lock --upgrade-package music-manager-runtime`.

The benchmarks time the check engine and the ffmpeg decode that the audio analyzer
runs, each with one worker and with the configured worker count, on FLAC files that
ffmpeg generates; each case runs one warmup round and five timed rounds. The default
test run skips them. `--benchmark-autosave` saves a baseline in `.benchmarks/`, which
git ignores, so each machine compares against its own runs; the compare run exits
with code 1 when a case's fastest round is more than 10% slower than in the latest
baseline.

The integration tests skip each tool that is not installed; the flac and clamscan
tests run only on a machine that has them. After they pass there, add a `[[run]]`
table for that machine to `src/beets_manager/actions/doctor/tested.toml`, with the versions
that `beets-manager doctor` prints, so that doctor reports them as tested.

`types/` contains stubs that correct the beets and pytest-benchmark annotations a
type checker cannot read; each names the package version it mirrors.
