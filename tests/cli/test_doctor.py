from typing import TYPE_CHECKING

from music_manager_runtime.testing import Recording

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.doctor import doctor
from tests.cli.harness import Harness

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
