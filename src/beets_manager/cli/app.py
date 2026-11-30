from cyclopts import App

from beets_manager.runtime.dirs import APP_NAME

# (name, import path, help): each command module is imported only when it runs.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    (
        "check",
        "beets_manager.cli.commands.check:app",
        "Check files for malware, damage, and lossy transcodes.",
    ),
)

app = App(
    name=APP_NAME,
    help="Checks, imports, and shares music in a beets library.",
    version_flags=(),
)
for name, import_path, summary in COMMANDS:
    app.command(import_path, name=name, help=summary)
