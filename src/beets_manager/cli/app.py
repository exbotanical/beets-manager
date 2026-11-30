from cyclopts import App

from beets_manager.runtime.dirs import APP_NAME

# (name, import path, help): each command module is imported only when it runs.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    (
        "check",
        "beets_manager.cli.commands.check:app",
        "Check files for malware, damage, and lossy transcodes.",
    ),
    (
        "import",
        "beets_manager.cli.commands.importing:app",
        "Check and match album folders and save plans; --apply imports them.",
    ),
    (
        "share",
        "beets_manager.cli.commands.share:app",
        "Share the albums that rules select, as symlinks.",
    ),
    (
        "audit",
        "beets_manager.cli.commands.audit:app",
        "Decode and test the library's files to find damage on disk.",
    ),
    (
        "cache",
        "beets_manager.cli.commands.cache:app",
        "Show the measurement cache, or delete rows of it.",
    ),
    (
        "doctor",
        "beets_manager.cli.commands.doctor:app",
        "Report the tools, configuration, locks, journals, and share drift.",
    ),
)

app = App(
    name=APP_NAME,
    help="Checks, imports, and shares music in a beets library.",
    version_flags=(),
)
for name, import_path, summary in COMMANDS:
    app.command(import_path, name=name, help=summary)
