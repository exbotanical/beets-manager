from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.actions import ActionRunner
from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import PathPatterns
from pydantic import ValidationError

from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import album_checker
from beets_manager.cli.justify import justifier
from beets_manager.cli.library import live_library, mutating
from beets_manager.config.loader import load_chosen_settings
from beets_manager.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.errors import LinkCollisionError, RuleError, ShareError
from beets_manager.sharing.overriding import Overriding
from beets_manager.sharing.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from beets_manager.sharing.service import ShareService, ShareSettings
from beets_manager.sharing.store import RuleStore
from beets_manager.sharing.trees import link_tree

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cyclopts.completion import CompletionContext

    from beets_manager.config.model import ShareTarget
    from beets_manager.importing.scope import RunScope
    from beets_manager.library.backend import LibraryBackend
    from beets_manager.sharing.rules import ShareRule
    from beets_manager.sharing.service import SyncReport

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
    return _service(context, name, target, live_library(context), dry_run=dry_run)


def share_imported(
    context: AppContext, library: LibraryBackend, scope: RunScope
) -> ExitCode:
    """Share the albums that the import of ``scope`` imported, in each share target.

    Each target, in configuration order, checks and links the imported albums
    that its rules select, removes the links of the albums that the import
    removed from the library, and removes no other link. The caller holds the
    mutation lock. A target that fails does not stop the next one; the result is
    a failure when any target failed or skipped an album.
    """
    code = ExitCode.OK
    justify = justifier(context, None, overriding=False).justify
    overriding = Overriding(PathPatterns(()), context.started.date(), justify)
    for name, target in context.settings.share.targets.items():
        context.notify(render.share_imported_target(name))
        service = _service(context, name, target, library, dry_run=False)
        shared = _share_scoped(context, name, service, scope, overriding)
        if shared is not ExitCode.OK:
            code = ExitCode.FAILURE
    return code


def _service(
    context: AppContext,
    name: str,
    target: ShareTarget,
    library: LibraryBackend,
    *,
    dry_run: bool,
) -> ShareService:
    return ShareService(
        library=library,
        store=RuleStore(context.dirs.share_rules(name)),
        links=link_tree(target, library.directory, context.dirs.share_links(name)),
        checker=album_checker(context),
        runner=ActionRunner(dry_run=dry_run, emit=context.emit, echo=True),
        settings=ShareSettings(dry_run),
    )


def _share_scoped(
    context: AppContext,
    name: str,
    service: ShareService,
    scope: RunScope,
    overriding: Overriding,
) -> ExitCode:
    try:
        plan = service.plan_scoped(service.rules(), scope.albums, scope.removed)
        context.notify(render.share_imported_start(plan))
        report = service.apply(plan, overriding)
    except (RuleError, ShareError, LinkCollisionError) as error:
        context.warn(str(error))
        return ExitCode.FAILURE
    code = _report(context, name, report)
    if plan.others:
        context.notify(render.share_backlog(name, plan.others))
    return code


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
    return _report(context, name, service.apply(plan, overriding))


def _report(context: AppContext, name: str, report: SyncReport) -> ExitCode:
    for album in report.skipped:
        context.warn(render.skipped_release(album, render.SHARE_CHECK_FAILED))
    if report.skipped:
        context.warn(render.share_check_hint(name, report.findings))
    context.notify(render.share_summary(report))
    return ExitCode.FAILURE if report.skipped else ExitCode.OK
