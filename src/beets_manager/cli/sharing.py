from typing import TYPE_CHECKING

from music_manager_runtime.actions import ActionRunner
from music_manager_runtime.dependencies import ensure_programs
from music_manager_runtime.scan import PathPatterns

from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode
from beets_manager.cli.engines import album_checker
from beets_manager.cli.justify import justifier
from beets_manager.device.adb import attached_device
from beets_manager.device.session import DeviceSync
from beets_manager.device.syncthing import SyncthingApi, gui_access
from beets_manager.errors import LinkCollisionError, RuleError, ShareError
from beets_manager.sharing.overriding import Overriding
from beets_manager.sharing.service import ShareService, ShareSettings
from beets_manager.sharing.store import RuleStore
from beets_manager.sharing.trees import link_tree
from beets_manager.tools import Tool, programs

if TYPE_CHECKING:
    from beets_manager.cli.context import AppContext
    from beets_manager.config.model import ShareTarget
    from beets_manager.importing.scope import RunScope
    from beets_manager.library.backend import LibraryBackend
    from beets_manager.sharing.service import SyncReport


def share_imported(
    context: AppContext, library: LibraryBackend, scope: RunScope
) -> ExitCode:
    """Share the albums that the import of ``scope`` imported, in each share target.

    Nothing is shared unless share_on_import is set and ``scope`` holds an album,
    or when a signal stopped the import. Each target, in configuration order,
    checks and links the imported albums that its rules select, removes the links
    of the albums that the import removed from the library, and removes no other
    link. The caller holds the mutation lock. A target that fails does not stop
    the next one; the result is a failure when any target failed or skipped an
    album.
    """
    sharing = context.settings.import_.share_on_import and scope.albums
    if not sharing or context.shutdown.draining:
        return ExitCode.OK
    code = ExitCode.OK
    justify = justifier(context, None, overriding=False).justify
    overriding = Overriding(PathPatterns(()), context.started.date(), justify)
    for name, target in context.settings.share.targets.items():
        context.notify(render.share_imported_target(name))
        service = target_service(context, name, target, library, dry_run=False)
        shared = _share_scoped(context, name, service, scope, overriding)
        if shared is not ExitCode.OK:
            code = ExitCode.FAILURE
    return code


def target_service(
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


def sync_device(context: AppContext, name: str, *, dry_run: bool) -> None:
    """Make the folder of the target's device equal the target's root.

    Nothing happens when the target has no device, or when its device is not
    attached. A dry run prints the changes against the root as it is now. The
    caller holds the mutation lock unless ``dry_run``.
    """
    target = context.settings.share.targets[name]
    if (settings := target.device) is None:
        return
    tools = ensure_programs(programs([Tool.ADB]), context.runner, context.search_path)
    device = attached_device(context.runner, tools.path(Tool.ADB), settings.model)
    if device is None:
        context.notify(render.device_absent(name, settings.model))
        return
    access = gui_access(settings.syncthing_config)
    context.redactor.add((access.api_key,))
    session = DeviceSync(
        settings=settings,
        root=target.root,
        device=device,
        syncthing=SyncthingApi(access),
        emit=context.emit,
        notify=context.notify,
        stop_if_draining=context.shutdown.stop_if_draining,
    )
    context.notify(render.device_start(settings.model, settings.path))
    if dry_run:
        context.notify(render.device_preview(session.preview()))
        return
    context.notify(render.device_summary(settings.model, session.run()))


def report_sync(context: AppContext, name: str, report: SyncReport) -> ExitCode:
    for album in report.skipped:
        context.warn(render.skipped_release(album, render.SHARE_CHECK_FAILED))
    if report.skipped:
        context.warn(render.share_check_hint(name, report.findings))
    context.notify(render.share_summary(report))
    return ExitCode.FAILURE if report.skipped else ExitCode.OK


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
    code = report_sync(context, name, report)
    if plan.others:
        context.notify(render.share_backlog(name, plan.others))
    return code
