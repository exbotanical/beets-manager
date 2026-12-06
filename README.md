# beets-manager

beets-manager checks downloaded music, imports it into a beets library, and shares
library albums as symlinks. It loads beets as a Python library from its own
installation, the bundled beets. The system beets, which the operating system's
package manager installs, provides the `beet` command.

## Install and update

Prerequisites: [uv](https://docs.astral.sh/uv/), and `ffmpeg`, `ffprobe`, `flac`,
`file`, and `clamscan` on `PATH`; `clamdscan` is used when clamd answers. Each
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
3. Record the passing run in `src/beets_manager/doctor/tested.toml`, as the
   Development section describes.
4. After the change reaches GitHub, update the installation as the Install and
   update section describes.

## Configuration

The configuration is `~/.config/beets-manager/config.toml`, or the file that the
global `--config PATH` names; a missing file means the defaults. Every default is
in `src/beets_manager/config/defaults.toml`, and a user file replaces any of
them. An invalid file stops every command with exit code 2.

| Table          | Keys                                                                                                                                                                                                                                                                                                                                                                                      |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[paths]`      | `downloads` (folders that `import` proposes without a PATH), `ignore` (paths or globs never scanned, such as the Soulseek incomplete folder), `share`, `replaced` (where `import --apply` moves the folder of each album that it replaces), `legacy_check_cache`                                                                                                                          |
| `[beets]`      | `config_dir` (the beets configuration directory; unset means beets' own lookup), `disabled_plugins`                                                                                                                                                                                                                                                                                       |
| `[lookup]`     | `musicbrainz` (`false` matches without MusicBrainz, as `import --no-musicbrainz` does), `musicbrainz_search_limit`, `discogs_search_limit` (unset means beets' `discogs.search_limit`), `stop_after_musicbrainz_errors`                                                                                                                                                                   |
| `[check]`      | `audio_extensions`, `image_extensions`, `note_extensions`, `lossless_codecs`, `audio_content_pattern`, `image_content_pattern`, `band_edges_hz`, `cutoff_drop_db`, `audible_dbfs`, `min_sample_rate_hz`, `max_damaged_frames`, `signature_max_age_days`, `malware_parallel_scans` (the clamdscan processes that run at once, at most `workers`; keep it at or below clamd's `MaxThreads`) |
| `[import]`     | `image_types` (MIME type of each image kept, and the extension it gets)                                                                                                                                                                                                                                                                                                                   |
| `[vocabulary]` | `category_names` (each genre that names a category, and that category; `import` drops such a genre from its proposals)                                                                                                                                                                                                                                                                    |
| `[resources]`  | `workers` (0 means one per physical core), `nice`, `io_class`                                                                                                                                                                                                                                                                                                                             |
| `[logging]`    | `level`, `max_bytes`, `backup_count`                                                                                                                                                                                                                                                                                                                                                      |
| `[output]`     | `heartbeat_seconds` (the interval of progress lines when stderr is not a terminal or `TERM` is `dumb`)                                                                                                                                                                                                                                                                                    |

Paths may start with `~`; every other path must be absolute.

## Commands

Results go to stdout; progress and notices go to stderr. On a terminal, each phase
of a command has one progress display, redrawn in place until the phase ends: the
files or folders done, the bytes done, the rate, the elapsed time, and the ETA,
then one row per item in progress with a spinner and that item's elapsed time.
When stderr is not a terminal or `TERM` is `dumb`, a progress line is printed
every `heartbeat_seconds` instead. When stdout is a terminal as well, results are
written through the progress display's console on stderr, which prints them above
the display.

`check` prints one line per failure or warning. A file that is neither audio nor
artwork, such as an `.m3u`, `.sfv`, or `Thumbs.db` file, fails no command: `check`
and `share` count such files in their summary, and `check` and `import` add that
the import deletes them unless `import.image_types` keeps them by their content.

`import` prints each finding that fails a folder, then starts the result of each
folder with `PASS` or `FAIL` and prints the reason for a failure on the next line;
its last notice lists each failed folder with its reason. The result of a passing
folder with files that are neither audio nor artwork ends with an `extras` line,
which counts them, lists their extensions, and states that the import deletes
them unless `import.image_types` keeps them; the result of a passing folder with files that have a warning ends with a
`warnings` line, which counts them and names each check with the detail of each
of its warnings, such as a file's damaged-frame count. After an album is
imported, `import --apply` moves the other images of its folder, by the MIME types
of `import.image_types`, into the album, deletes the folder with its other files,
and prints one line that counts the images moved and the files deleted.
`import --apply` lists each skipped folder with its reason after its summary. When
an album fails to import, beets-manager rolls it back and imports the next album;
the summary counts each such album as failed, and the list ends with its folder and
the reason. Colour is used on a terminal only, and `NO_COLOR` turns it off.

Every warning and error logged, including those of beets and its libraries, goes
to the log file with its traceback. `-v` also prints one line for each of them on
stderr, a line for each file done, and the lines that the default output
condenses: each file that is neither audio nor artwork, each finding that does not
fail an `import` folder, the file of each track in an `import` result, the folder
and destination of each album that `import --apply` asks no question about, and
each image moved and file deleted by `import --apply`. The log file records those
lines without `-v`. `-q` prints no progress and no informational notices, only
warnings and errors. `beets-manager COMMAND --help` lists each command's options.

```bash
# Check files for malware, damage, and lossy transcodes.
beets-manager check ~/Downloads/soulseek/complete/album --skip-check '*/Scans/*'

# Check and match album folders, print how each would be imported, save a plan.
beets-manager import ~/Downloads/soulseek/complete/album --id 1a2b3c4d-...

# Ask about the saved plan of each folder in paths.downloads, wait while one file
# sets every album's category and genres, then import them; --dry-run prints every
# change only.
beets-manager import --apply --dry-run

# Import the saved plans of the folders in the current directory.
beets-manager import --apply .

# Ask for the release ID of each folder that import matched to no release.
beets-manager import --identify

# Share an artist's albums, list the rules, and make the share match them.
beets-manager share add --artist 'Nurse With Wound'
beets-manager share list
beets-manager share sync --dry-run

# Decode and test library files to find damage on disk.
beets-manager audit 'albumartist:Godz'

# Show the measurement cache; prune stale rows; clear all but malware results.
beets-manager cache stats
beets-manager cache prune --dry-run
beets-manager cache clear

# Report tool and beets versions, clamd, signatures, folders, the lock, journals,
# and share drift.
beets-manager doctor

# Print the bash completion script.
beets-manager completion > ~/.local/share/bash-completion/completions/beets-manager
```

`import` proposes a category and at most five genres for each album, and prints
the source of each. Two genres match when they are equal after ignoring letter
case, spaces, hyphens, `&`, the word `and`, and punctuation other than `/`. The
genres come from three sources, in this order: the matched release's genres in its
metadata source (the Discogs styles, or the MusicBrainz genres), the genres of the
artist's library albums, most common first, and the genres in the files' tags, most
frequent first. A genre that names a category is dropped: a library category, or a
key of `vocabulary.category_names`. A genre that an earlier source proposed is
proposed once. A genre takes the spelling of the most library albums that have it;
a genre that no library album has gets Title Case, in which `a`, `and`, `in`, `of`,
and `the` stay lower case after the first word, and each part after a hyphen is
capitalised. Every command sets the beets option `musicbrainz.genres` to `yes`,
because beets reads no MusicBrainz genres without it.

The category is the most common category of the library's albums by the same album
artist. Without one, it is the category of the library albums that share the most
proposed genres, each album counting once per shared genre; a tie goes to the
category of more library albums, and then to the category that sorts first. Without
one, it is the library category that the most dropped genres of the release and of
the files' tags name, through `vocabulary.category_names`, the release's genre first
on a tie. Without one, `import` proposes no category.

`import` sets the beets option `musicbrainz.search_limit` to
`lookup.musicbrainz_search_limit`, and `discogs.search_limit` to
`lookup.discogs_search_limit` when that is set. Each option sets how many candidates
beets fetches from its source for a folder: one search, then one lookup per
candidate. beets sends at most one MusicBrainz request per second and retries a
failed request up to 6 times. `import --no-musicbrainz`, or
`lookup.musicbrainz = false`, adds `musicbrainz` to the beets option
`disabled_plugins`, so that `import` matches the folders against the other sources
only. `import --apply` ignores `lookup.musicbrainz` and rejects `--no-musicbrainz`,
because it looks up the release that each plan names.

beets matches a folder whose MusicBrainz search or lookup fails against the other
sources. When `lookup.stop_after_musicbrainz_errors` folders in a row get a
MusicBrainz error, `import` stops before the remaining folders and keeps their
plans; after its summary, it prints one notice that names the MusicBrainz errors and
`import --no-musicbrainz`, lists the remaining folders, and exits with code 1. A
folder that MusicBrainz answers resets the count, and a folder that `import` does
not look up, such as one that fails its checks, leaves the count as it is.

Without a PATH, `import --apply` applies the saved plans of the folders that
`import` proposes without a PATH, and no other plan; it applies the plan of another
folder only when that folder is given. It first removes each saved plan whose
folder no longer exists and lists those folders; `--dry-run` lists them and removes
nothing.

`import --apply PATH...` applies the saved plan of each PATH that has one. A PATH
without a plan stands for each folder directly in it that has a plan and that
`paths.ignore` does not match, so `import --apply .` applies the plans in the
current directory; the saved plans of folders directly in it that no longer exist
are removed and listed as above. A PATH that selects no plan is skipped with a
notice, and a PATH that is not a folder stops the command with exit code 2 before
anything is imported. Plans are found by the path as given, so a path through a
symbolic link finds no plan. When no plan is selected, the command exits with
code 2.

`import --apply` imports each folder as a whole or not at all, and skips a folder,
with a warning that states the reason, when the folder is in the library, is inside
another selected folder, no longer exists, has a file that fails a check, or has a
file added, removed, or changed since its plan was saved. The other folders are
asked about and imported as usual; when no folder remains, nothing is asked. The
command exits with code 1 when it skipped a folder for one of these reasons or an
album failed to import; a skipped PATH without a plan and an album declined at a
question do not count as failures. `import` fails a folder that is in the library,
so that no plan is saved for it.

`import` records each folder that fails only because no release fits it: beets
found no candidate, the best match is below the similarity threshold, or files
match no track of the release. It records a folder only when every metadata source
answered; after a MusicBrainz or Discogs error, any record of the folder stays as it
was, and the next `import` looks the folder up again. Any other outcome removes the
record, and `import` removes and lists the records of folders that no longer
exist.

`import --identify [PATH...]` selects the recorded folders by the PATH rules of
`import --apply`, prints each folder with its reason and best candidate, and asks
`MusicBrainz or Discogs release ID (Enter skips, q quits):`. An ID proposes the
folder against that release at any similarity, as `import FOLDER --id ID` does,
with `--no-musicbrainz` and `--skip-check` if given. When the folder passes, its
plan is saved and its record removed; when it fails, the command prints the reason,
keeps or removes the record as `import` does, and asks again. Enter moves to the
next folder; `q`, the end of standard input, or Ctrl+C and then Enter stops, and
the remaining records stay. The command ends with the counts of folders planned,
skipped, and still unmatched, and exits with code 0, or with the code of a signal
that stopped it. It imports nothing, so `import --apply` imports the new plans. It
needs a terminal, and rejects `--apply`, `--dry-run`, and `--id`.

beets passes an ID to every enabled metadata source. MusicBrainz takes any text
that contains a release ID, such as `https://musicbrainz.org/release/ID`; Discogs
takes the release number as `123`, `r123`, or `[r123]`, or a `discogs.com` release
URL.

`import --apply` asks every question of every album before the first import. The
questions of an album with missing tracks include `import it incomplete? [y/N]`.
`import` plans to replace the library album that blocks a folder, because the
album has the folder's release or beets would skip the folder as its duplicate,
when exactly one library album blocks the folder, every file of that album is in
one folder, and that folder is inside the library and is not the library folder.
When one of these conditions is false, the folder fails with a reason that names
the condition. When a plan replaces a library album, the questions of that album
include `replace it? [y/N]`, after a warning that names the library album by album
artist, album, year, the file formats that beets records for its tracks (such as
`AAC`, `ALAC`, `FLAC`, and `MP3`), and folder. An answer of `y` or `yes` imports
the album, removes the library album's rows without deleting its files, moves its
folder to `paths.replaced/RUN/PATH`, prints `replaced: FOLDER moved to TARGET`, and
moves the imported album to the path it has without the old album beside it; the
old folder stays in place when other library tracks are in it. `RUN` is the date
and time that the command started, such as `20261201T221500`, and `PATH` is the
folder's path in the library; a `TARGET` that exists already gets ` (2)`, ` (3)`,
and so on. The default `paths.replaced` is `/tmp/beets-manager/replaced`, so a
replaced folder stays until the next reboot clears `/tmp`. When `paths.replaced` is
on another filesystem than the library, such as a tmpfs `/tmp`, the move copies the
folder and then deletes it; a copy that fails, such as on a full filesystem,
deletes the partial copy and keeps the folder, and the next command that settles
interrupted imports tries the move again. Any other answer skips the album with the
reason `not replacing FOLDER` and keeps its plan. With `--dry-run`, the command asks
the same question and prints the removal and the move without making them.

After those questions, `import --apply` writes one TOML file, the sheet, with an
`[[album]]` table for each album that the answers keep. The sheet is a new file in
`~/.local/state/beets-manager/import/` whose name starts with the date and time of
the run. The command prints one line with its absolute path and waits:

```text
edit /home/me/.local/state/beets-manager/import/20261130T221500-k3j9x2a1.toml, save it, then press Enter; q then Enter imports nothing:
```

After Enter, the command reads the sheet; `--dry-run` waits for it as well. Each
table contains the album's `folder`, its release match as a comment, and its
proposed `category` and `genres`, each followed by its source as a comment; the
comments at the top of the file list the categories and genres of library albums.

```toml
[[album]]
# match: 97.5%  Steve Reich - Drumming (1974), 2 tracks, Discogs 440955
folder = "/home/me/Downloads/soulseek/complete/Drumming"
category = "other" # from albums by Steve Reich
genres = [
    "Minimalism", # from Discogs release
    "Classical", # from albums by Steve Reich
]
```

A file saved unchanged accepts every proposal, and `genres = []` or `genres = "-"`
sets no genres. `import --apply` sets the beets option `lastgenre.auto` to `no`, so
that the `lastgenre` plugin leaves the genres that the sheet sets. When the file is
not valid TOML, contains a key other than `folder`, `category`, and `genres`, gives
a value of another type or an empty category, or does not list each album exactly
once, the command rewrites the sheet with one `# ERROR:` comment per problem at the
top, prints its path again, and waits for Enter again. When the sheet sets
categories or genres that no library album has, the command names them and asks
`use them? [y/N]` once for the whole sheet; any answer other than `y` or `yes` adds
an `# ERROR:` comment that names the refused values and waits again. An answer of
`q` at the path prompt, or the end of standard input, imports nothing, keeps the
sheet, and exits with code 1. Once the sheet is accepted, the command removes it and
prints its path; with `--dry-run`, it keeps the sheet and prints where it is. When
standard input is not a terminal, the command exits with code 2 before the checks.

`cache stats` reports the rows of an analyzer whose program is not installed as
version unknown, and `cache prune` keeps those rows.

Writing tags gives each imported file a new SHA-256, so `import --apply` copies
the `stream`, `audio`, and `flac` measurements of each source file to its imported
file, and the next `check` or `share sync` does not decode the file again. That
run measures the imported file's `content` and `malware` again, because the
description that `file` prints can name the ID3 version, and no malware scan has
read the new bytes.

`import --apply`, `share add|remove|sync`, and `cache prune|clear` take an
exclusive lock, and first settle any import that a crash or a signal interrupted.
A first Ctrl+C finishes the album in progress; a second one rolls it back.

## Files

| What                            | Where                                                |
| ------------------------------- | ---------------------------------------------------- |
| Log, rotated                    | `~/.local/state/beets-manager/log/beets-manager.log` |
| Import plans                    | `~/.local/state/beets-manager/plans/`                |
| Unmatched folders               | `~/.local/state/beets-manager/unmatched/`            |
| Import sheets                   | `~/.local/state/beets-manager/import/`               |
| Journals of imports in progress | `~/.local/state/beets-manager/journal/`              |
| Lock                            | `~/.local/state/beets-manager/mutate.lock`           |
| Measurement cache               | `~/.cache/beets-manager/checks.sqlite3`              |
| Share rules                     | `~/.local/share/beets-manager/share.toml`            |

The first cache open copies the malware results of `~/.cache/soulseek/check.tsv`.
Each run logs one `perf` record with its timings.

## Exit codes

| Code     | Meaning                                                                                                                                                                                             |
| -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0        | Success; warnings and skipped albums do not count as failures                                                                                                                                       |
| 1        | A check failed, an import or share change failed, the lock is held, or an unexpected error occurred, logged with its traceback                                                                      |
| 2        | A usage, configuration, missing-tool, or beets version error, or an `OSError` that the command does not handle, including one raised before the command starts, such as an unwritable log directory |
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
```

Before each commit, the hooks of `.pre-commit-config.yaml` end each text file with
one newline, remove trailing whitespace, and run `uv lock`, `ruff check --fix`,
`ruff format`, `tombi format` and `tombi lint` on TOML files, `yamllint` on YAML
files, `mdformat` on Markdown files, and `lint-imports`; a hook that changes a file
stops the commit so that the change can be staged. The commit-msg hook rejects a
message that breaks the Conventional Commits rules of
`@commitlint/config-conventional`, which `[tool.commitizen]` in `pyproject.toml`
encodes.

On each push to `master` and on each pull request against `master`, GitHub Actions
runs `scripts/check.bash` in one job. A second job installs ffmpeg, flac, file, and
ClamAV with its current signatures, then runs the integration tests and the
benchmarks; it compares no baseline, because each run uses a different machine. A
third job runs every hook on every file and, on a pull request that Dependabot did
not open, applies the commit-msg rules to each commit of the pull request.

Each week, Dependabot opens one pull request that updates the actions, the hook
revisions, the uv dependencies, and `uv.lock`. The `ruff-pre-commit` hook revision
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
tests run only on a machine that has them, such as eve. After they pass there, add
a `[[run]]` table for that machine to `src/beets_manager/doctor/tested.toml`, with
the versions that `beets-manager doctor` prints, so that doctor reports them as
tested.

`typings/` contains stubs that correct the beets and pytest-benchmark annotations a
type checker cannot read; each names the package version it mirrors.
