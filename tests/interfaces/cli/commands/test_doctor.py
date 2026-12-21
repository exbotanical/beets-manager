from typing import TYPE_CHECKING

from music_manager_runtime.testing import Recording

from beets_manager.interfaces.cli.commands.doctor import doctor
from beets_manager.workflows.codes import ExitCode
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

CLAMD = [
    (("*/clamdscan", "--version"), Recording(stdout=b"ClamAV 1.5.4/1/no date\n")),
    (("*/clamdscan", "--ping"), Recording()),
]


def test_doctor_reports_each_probe_and_fails_only_on_failures(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = harness.run(lambda ctx: doctor(ctx=ctx), CLAMD)
    # A probe prints one line per problem it finds, and one when it finds none.
    probes = list(dict.fromkeys(line.split()[1] for line in harness.output_lines()))
    assert (code, probes) == (
        ExitCode.OK,
        [
            "beets:",
            "ffmpeg:",
            "ffprobe:",
            "flac:",
            "file:",
            "clamscan:",
            "clamdscan:",
            "compatibility:",
            "clamd:",
            "signatures:",
            "directories:",
            "lock:",
            "journals:",
            "share:",
        ],
    )


def test_doctor_warns_of_a_version_it_cannot_read(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unreadable = (("*/ffmpeg", "-version"), Recording(stdout=b"ffmpeg version N-1\n"))
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = harness.run(lambda ctx: doctor(ctx=ctx), [unreadable, *CLAMD])
    ffmpeg = [line for line in harness.output_lines() if " ffmpeg: " in line]
    assert (code, ffmpeg) == (
        ExitCode.OK,
        ["warning  ffmpeg: ffmpeg -version printed no version"],
    )


def test_doctor_reports_the_drift_of_each_target(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    mirror = f'share.targets.mirror = {{ links = "hardlink", root = "{tmp_path}" }}'
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"', mirror)
    code = harness.run(lambda ctx: doctor(ctx=ctx), CLAMD)
    share = [line for line in harness.output_lines() if " share: " in line]
    assert (code, share) == (
        ExitCode.OK,
        [
            "ok       share: soulseek: no share rules",
            "ok       share: mirror: no share rules",
        ],
    )
