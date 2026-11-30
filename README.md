# beets-manager

beets-manager checks downloaded music, imports it into a beets library, and shares
library albums as symlinks. It replaces `soulseek_check`, `soulseek_import`,
`soulseek_share`, and the beets `proposal` plugin. It loads beets 2.14.1 as a
library, and its installation also provides the `beet` command of that version, so
one beets version writes `library.db`.

## Install and update

Prerequisites: [uv](https://docs.astral.sh/uv/), and `ffmpeg`, `ffprobe`, `flac`,
`file`, and `clamscan` on `PATH`; `clamdscan` is used when clamd answers.

On a checkout of this repository, install or update with:

```bash
scripts/install.bash
```

The script installs `beets-manager` and `beet` into `~/.local/bin` from one uv
tool environment, at the versions `uv.lock` pins. Run it again after each update
of the checkout. `type -a beet` must then list only `~/.local/bin/beet`.

On eve, which holds the library, remove the pacman beets once the installed one
reads the library:

```bash
pacman -Q beets                       # if newer than 2.14.1, stop: re-pin beets first
~/.local/bin/beet version             # beets version 2.14.1
~/.local/bin/beet ls -a | head        # lists albums
sudo pacman -Rns beets
```

## Configuration

The configuration is `~/.config/beets-manager/config.toml`, or the file that the
global `--config PATH` names; a missing file means the defaults. Every default is
in `src/beets_manager/config/defaults.toml`, and a user file replaces any of
them. An invalid file stops every command with exit code 2.

| Table | Keys |
| --- | --- |
| `[paths]` | `downloads` (folders that `import` proposes without a PATH), `ignore` (paths or globs never scanned, such as the Soulseek incomplete folder), `share`, `replaced`, `replaced_log`, `archive_subfolder`, `legacy_check_cache` |
| `[beets]` | `config_dir` (the beets configuration directory; unset means beets' own lookup), `disabled_plugins` |
| `[check]` | `audio_extensions`, `image_extensions`, `note_extensions`, `lossless_codecs`, `audio_content_pattern`, `image_content_pattern`, `band_edges_hz`, `cutoff_drop_db`, `audible_dbfs`, `min_sample_rate_hz`, `max_damaged_frames`, `signature_max_age_days` |
| `[import]` | `image_types` (MIME type of each image kept, and the extension it gets) |
| `[resources]` | `workers` (0 means one per physical core), `nice`, `io_class` |
| `[logging]` | `level`, `max_bytes`, `backup_count` |
| `[output]` | `heartbeat_seconds` (the interval of progress lines when stderr is not a terminal) |

Paths may start with `~`; every other path must be absolute.

## Commands

Results go to stdout; progress and notices go to stderr. `-q` prints no progress
and no informational notices, only warnings and errors; `-v` prints a line for each
file done. `beets-manager COMMAND --help` lists
each command's options.

```bash
# Check files for malware, damage, and lossy transcodes.
beets-manager check ~/Downloads/soulseek/complete/album --skip '*/Scans/*'

# Check and match album folders, print how each would be imported, save a plan.
beets-manager import ~/Downloads/soulseek/complete/album --id 1a2b3c4d-...

# Ask about each saved plan, then import it; --dry-run prints every change only.
beets-manager import --apply --dry-run

# Also import an album that replaces a library album outside the archive.
beets-manager import --apply --replace ~/Downloads/soulseek/complete/album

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

# Report tool versions, clamd, signatures, folders, the lock, journals, share drift.
beets-manager doctor
```

`import --apply`, `share add|remove|sync`, and `cache prune|clear` take an
exclusive lock, and first settle any import that a crash or a signal interrupted.
A first Ctrl+C finishes the album in progress; a second one rolls it back.

## Files

| What | Where |
| --- | --- |
| Log, rotated | `~/.local/state/beets-manager/log/beets-manager.log` |
| Import plans | `~/.local/state/beets-manager/plans/` |
| Journals of imports in progress | `~/.local/state/beets-manager/journal/` |
| Lock | `~/.local/state/beets-manager/mutate.lock` |
| Measurement cache | `~/.cache/beets-manager/checks.sqlite3` |
| Share rules | `~/.local/share/beets-manager/share.toml` |

The first cache open copies the malware results of `~/.cache/soulseek/check.tsv`.
Each run logs one `perf` record with its timings.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success; warnings and skipped albums do not count as failures |
| 1 | A check failed, an import or share change failed, or the lock is held |
| 2 | A usage, configuration, or missing-tool error |
| 130, 143 | Stopped by SIGINT or SIGTERM |

## Profiling and stalls

```bash
uv tool install py-spy
py-spy record -o profile.svg -- beets-manager check ~/Music/album
py-spy dump --pid PID
kill -USR1 PID                         # every thread's stack, on stderr
```

## Development

```bash
uv sync --frozen
uv run beets-manager --help
scripts/check.bash                     # format, lint, type check, tests with coverage
uv run pytest -m integration           # runs the real tools; skips absent ones
```

The integration tests skip each tool that is not installed; the flac and clamscan
tests run only on a machine that has them, such as eve. After they pass there, add
a `[[run]]` table for that machine to `src/beets_manager/doctor/tested.toml`, with
the versions that `beets-manager doctor` prints, so that doctor reports them as
tested.

`typings/` holds stubs that correct beets annotations a type checker cannot read;
each names the beets version it mirrors.
