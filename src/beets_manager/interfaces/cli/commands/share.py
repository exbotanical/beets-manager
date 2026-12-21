from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import PathPatterns
from pydantic import ValidationError

from beets_manager.actions.share.override import Overriding
from beets_manager.actions.share.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from beets_manager.common.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.core.config.loader import load_chosen_settings
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.console.justify import justifier
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import live_library, mutating
from beets_manager.workflows.share import report_sync, sync_device, target_service

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cyclopts.completion import CompletionContext

    from beets_manager.actions.share.rules import ShareRule
    from beets_manager.actions.share.service import ShareService

app = App(name="share", help="Share the albums that rules select, in each target.")


def configured_targets(context: CompletionContext) -> list[str]:
    """Return the target names of the configuration that the command line names."""
    typed = context["config"].raw
    dirs = BeetsManagerDirs.for_app(APP_NAME)
    config = None if typed is None else Path(typed)
    return list(load_chosen_settings(config, dirs.config_file).share.targets)


type Context = Annotated[AppContext, Parameter(parse=False)]
type Target = Annotated[str, Parameter(completer=configured_targets)]
SPECIFIER_USAGE = "give --artist, --album with an optional --artist, --path, or --query"


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class RuleOptions:
    """The one rule that the options specify.

    Parameters
    ----------
    artist
        Albums whose album artist is ARTIST; with --album, that album of ARTIST.
    album
        Albums titled ALBUM.
    path
        The albums with files under PATH.
    query
        Albums that the beets query QUERY selects, such as 'albumartist:Godz year:1968'.
    exclude
        Remove the albums the rule selects from the share, whatever other rules select.

    """

    artist: str | None = None
    album: str | None = None
    path: Path | None = None
    query: str | None = None
    exclude: Annotated[bool, Parameter(negative=())] = False

    def rule(self) -> ShareRule:
        try:
            match (self.artist, self.album, self.path, self.query):
                case (str() as artist, None, None, None):
                    return ArtistRule(artist=artist, exclude=self.exclude)
                case (artist, str() as album, None, None):
                    return AlbumRule(album=album, artist=artist, exclude=self.exclude)
                case (None, None, Path() as path, None):
                    return PathRule(path=path.absolute(), exclude=self.exclude)
                case (None, None, None, str() as query):
                    return QueryRule(query=query, exclude=self.exclude)
                case _:
                    raise UsageError(SPECIFIER_USAGE)
        except ValidationError:
            raise UsageError(SPECIFIER_USAGE) from None


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class SyncOptions:
    """How the share changes.

    Parameters
    ----------
    dry_run
        Print the changes and change nothing; run no checks.
    skip_check
        Override the failures of every check, the malware and content checks
        included, on the files whose absolute path matches this glob; each
        override asks for a justification, which the album's check_overrides
        field records; repeatable.
    reason
        Justify each override with this text, and ask nothing; needed without a
        terminal.

    """

    dry_run: Annotated[bool, Parameter(negative=())] = False
    skip_check: Annotated[
        tuple[str, ...], Parameter(name=["--skip-check", "-s"], negative=())
    ] = ()
    reason: str | None = None


NO_RULE = RuleOptions()
DEFAULT_SYNC = SyncOptions()


@app.command(name="add")
def add(
    target: Target,
    /,
    *,
    rule: RuleOptions = NO_RULE,
    options: SyncOptions = DEFAULT_SYNC,
    sync: Annotated[bool, Parameter(negative="--no-sync")] = True,
    ctx: Context,
) -> ExitCode:
    """Add a rule, print the albums it selects, and sync the share.

    Parameters
    ----------
    target
        The name of the share target, a key of share.targets.
    rule
        The rule.
    options
        How the share changes.
    sync
        Sync the share after adding the rule.
    ctx
        The services of this invocation.

    """
    specified = rule.rule()
    overriding = _overriding(ctx, options)
    service = share_service(ctx, target, dry_run=options.dry_run)
    with mutating(ctx, lambda: service.library, dry_run=options.dry_run):
        selection, rules = service.add(specified)
        for line in render.share_selection(selection):
            ctx.emit(line)
        return _sync(ctx, target, service, rules, overriding) if sync else ExitCode.OK


@app.command(name="remove")
def remove(
    target: Target,
    /,
    *,
    rule: RuleOptions = NO_RULE,
    options: SyncOptions = DEFAULT_SYNC,
    sync: Annotated[bool, Parameter(negative="--no-sync")] = True,
    ctx: Context,
) -> ExitCode:
    """Remove each rule equal to the one the options give, and sync the share.

    Parameters
    ----------
    target
        The name of the share target, a key of share.targets.
    rule
        The rule.
    options
        How the share changes.
    sync
        Sync the share after removing the rule.
    ctx
        The services of this invocation.

    """
    specified = rule.rule()
    overriding = _overriding(ctx, options)
    service = share_service(ctx, target, dry_run=options.dry_run)
    with mutating(ctx, lambda: service.library, dry_run=options.dry_run):
        rules = service.remove(specified)
        ctx.notify(render.share_removed(specified))
        return _sync(ctx, target, service, rules, overriding) if sync else ExitCode.OK


@app.command(name="list")
def list_rules(target: Target, /, *, ctx: Context) -> ExitCode:
    """Print each rule and the albums it selects.

    Parameters
    ----------
    target
        The name of the share target, a key of share.targets.
    ctx
        The services of this invocation.

    """
    service = share_service(ctx, target, dry_run=True)
    rules = service.rules()
    ctx.notify(render.share_rules_start(rules, service.store.path))
    selections = service.select(rules)
    for selection in selections:
        for line in render.share_selection(selection):
            ctx.emit(line)
    ctx.notify(render.share_rules_summary(selections))
    return ExitCode.OK


@app.command(name="sync")
def sync_share(
    target: Target, /, *, options: SyncOptions = DEFAULT_SYNC, ctx: Context
) -> ExitCode:
    """Check the albums not yet shared, then make the share equal the rules' albums.

    Parameters
    ----------
    target
        The name of the share target, a key of share.targets.
    options
        How the share changes.
    ctx
        The services of this invocation.

    """
    overriding = _overriding(ctx, options)
    service = share_service(ctx, target, dry_run=options.dry_run)
    with mutating(ctx, lambda: service.library, dry_run=options.dry_run):
        return _sync(ctx, target, service, service.rules(), overriding)


def share_service(context: AppContext, name: str, *, dry_run: bool) -> ShareService:
    """Return the service of the share target ``name``."""
    targets = context.settings.share.targets
    if (target := targets.get(name)) is None:
        message = f"no share target {name}; the targets are {', '.join(targets)}"
        raise UsageError(message)
    return target_service(context, name, target, live_library(context), dry_run=dry_run)


def _overriding(context: AppContext, options: SyncOptions) -> Overriding:
    skip = options.skip_check
    checking = bool(skip) and not options.dry_run
    justify = justifier(context, options.reason, overriding=checking).justify
    return Overriding(PathPatterns(skip), context.started.date(), justify)


def _sync(
    context: AppContext,
    name: str,
    service: ShareService,
    rules: Sequence[ShareRule],
    overriding: Overriding,
) -> ExitCode:
    plan = service.plan(rules)
    context.notify(render.share_start(plan))
    for rule in plan.stopped:
        context.warn(render.share_stopped(rule))
    code = report_sync(context, name, service.apply(plan, overriding))
    sync_device(context, name, dry_run=service.settings.dry_run)
    return code
