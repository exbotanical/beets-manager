from typing import TYPE_CHECKING

from music_manager_runtime.cli import command_app

from beets_manager.common.dirs import APP_NAME

if TYPE_CHECKING:
    from music_manager_runtime.cli import CommandEntry

COMMANDS: tuple[CommandEntry, ...] = (
    (
        "check",
        "beets_manager.interfaces.cli.commands.check:app",
        "Check releases for malware, damage, and lossy transcodes.",
    ),
    (
        "import",
        "beets_manager.interfaces.cli.commands.import_:app",
        "Plan releases, then import each release whose plan is accepted.",
    ),
    (
        "status",
        "beets_manager.interfaces.cli.commands.status:app",
        "Print the cached plan of each release, running nothing.",
    ),
    (
        "share",
        "beets_manager.interfaces.cli.commands.share:app",
        "Share the albums that rules select, as symlinks.",
    ),
    (
        "write",
        "beets_manager.interfaces.cli.commands.write:app",
        "Rewrite the tags of library albums as the source of each release has them.",
    ),
    (
        "rematch",
        "beets_manager.interfaces.cli.commands.rematch:app",
        "Set the sided field of library albums, and rematch their sided releases.",
    ),
    (
        "audit",
        "beets_manager.interfaces.cli.commands.audit:app",
        "Decode and test the library's files to find damage on disk.",
    ),
    (
        "cache",
        "beets_manager.interfaces.cli.commands.cache:app",
        "Show the measurement cache, or delete rows of it.",
    ),
    (
        "doctor",
        "beets_manager.interfaces.cli.commands.doctor:app",
        "Report the tools, configuration, locks, journals, and share drift.",
    ),
    (
        "serve",
        "beets_manager.interfaces.cli.commands.serve:app",
        "Serve the web app on 127.0.0.1 until a signal stops it.",
    ),
    (
        "completion",
        "beets_manager.interfaces.cli.commands.completion:app",
        "Print the bash completion script.",
    ),
)

app = command_app(
    APP_NAME, "Checks, imports, and shares music in a beets library.", COMMANDS
)
