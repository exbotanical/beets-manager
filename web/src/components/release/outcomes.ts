import { plainText } from '../common/parts'

import type {
    DetailView,
    FailureView,
    LibraryAlbumView,
    ReasonView,
    ReplacementView,
    SourceFailureView,
    SplitAlbumView,
    StopperView,
    TrackView,
} from '../../api/generated/types.gen'
import type { Part, Tone } from '../common/parts'

/** One line of a reason: the check it names, if any, with its outcome and facts. */
export interface ReasonLine {
    label: null | string
    outcome: null | StopperView['outcome']
    parts: Part[]
}

const HZ_PER_KHZ = 1000
const PERCENT = 100

/** Returns what a check found in one file. */
export function detailParts(detail: DetailView): Part[] {
    switch (detail.kind) {
        case 'not_media': {
            return [text('Neither audio nor artwork')]
        }
        case 'content_mismatch': {
            return [text('Content reads as '), code(detail.description)]
        }
        case 'undecodable': {
            return [text('ffmpeg cannot decode the file')]
        }
        case 'damaged_frames': {
            return [
                num(String(detail.count)),
                text(` damaged ${noun(detail.count, 'frame')}`),
            ]
        }
        case 'tags_after_stream': {
            return [text('Tags after the FLAC stream: '), ...codes(detail.trailers)]
        }
        case 'flac_test_failed': {
            return [text('flac -t reports an error')]
        }
        case 'lowpass_cutoff': {
            return cutoffParts(detail.drop_db, detail.edge_hz)
        }
        case 'malware_found': {
            return [text('Malware found: '), code(detail.signature)]
        }
        default: {
            return unknown(detail)
        }
    }
}

/** Returns why a component failed, by its facts. */
export function failureParts(failure: FailureView): Part[] {
    switch (failure.kind) {
        case 'check': {
            return checkParts(failure.path, failure.detail, failure.others)
        }
        case 'no_candidates':
        case 'unreadable_files':
        case 'source_failed':
        case 'empty_group':
        case 'below_threshold': {
            return matchParts(failure)
        }
        case 'incomplete':
        case 'tracks_unavailable': {
            return completenessParts(failure)
        }
        case 'in_library':
        case 'many_blocking':
        case 'split_album':
        case 'outside_library': {
            return libraryParts(failure)
        }
        default: {
            return unknown(failure)
        }
    }
}

/** Returns the lines of a reason: one per component that stops an import. */
export function reasonLines(reason: ReasonView): ReasonLine[] {
    return reason.kind === 'not_accepted'
        ? reason.stoppers.map(stopper => stopperLine(stopper, reason.stoppers))
        : [{ label: null, outcome: null, parts: releaseParts(reason) }]
}

/** Returns a line of a reason as text: its label, if any, and its facts. */
export function reasonLineText(line: ReasonLine): string {
    return (line.label === null ? '' : `${line.label}: `) + plainText(line.parts)
}

/** Returns a track as the missing tracks list it: "disc 1, track 3: Reprise". */
export function trackText(track: TrackView): string {
    return `disc ${String(track.disc)}, track ${String(track.number)}: ${track.title}`
}

/** Returns the replaced album's artist, title, year, and formats. */
export function replacedName(replacement: ReplacementView): string {
    const { album } = replacement
    if (album === null) {
        return 'the library album'
    }
    const details = [
        ...(album.year === null ? [] : [String(album.year)]),
        ...album.formats,
    ]
    const named = `${album.artist} - ${album.album}`
    return details.length > 0 ? `${named} (${details.join(', ')})` : named
}

function stopperLine(stopper: StopperView, stoppers: readonly StopperView[]): ReasonLine {
    return {
        label: stopper.label,
        outcome: stopper.outcome,
        parts: stopperParts(stopper, stoppers),
    }
}

function stopperParts(stopper: StopperView, stoppers: readonly StopperView[]): Part[] {
    if (stopper.failure !== null) {
        return failureParts(stopper.failure)
    }
    if (stopper.blocked_by !== null) {
        const blocker = stoppers.find(other => other.name === stopper.blocked_by)
        return [text(`Blocked by ${blocker?.label ?? stopper.blocked_by}`)]
    }
    return [text(stopper.outcome === 'fail' ? 'Failed' : 'Did not run')]
}

function releaseParts(reason: Exclude<ReasonView, { kind: 'not_accepted' }>): Part[] {
    switch (reason.kind) {
        case 'too_deep':
        case 'no_audio':
        case 'holds_releases':
        case 'inside_release': {
            return rejectionParts(reason)
        }
        case 'gone':
        case 'changed_while_checked':
        case 'damaged_cache':
        case 'changed_since_plan':
        case 'unreadable': {
            return lossParts(reason)
        }
        case 'source_not_searched':
        case 'duplicate_in_run':
        case 'declined_incomplete':
        case 'not_replacing': {
            return refusalParts(reason)
        }
        case 'no_planned_candidate':
        case 'duplicate_in_library': {
            return importSkipParts(reason)
        }
        case 'locked':
        case 'closing':
        case 'interrupted':
        case 'error': {
            return jobParts(reason)
        }
        default: {
            return unknown(reason)
        }
    }
}

function rejectionParts(
    reason: Extract<
        ReasonView,
        { kind: 'holds_releases' | 'inside_release' | 'no_audio' | 'too_deep' }
    >,
): Part[] {
    switch (reason.kind) {
        case 'too_deep': {
            return [text('It has audio files more than one folder below it')]
        }
        case 'no_audio': {
            return [text('It has no audio files')]
        }
        case 'holds_releases': {
            return [text('Its audio files are in folders that are not named as discs')]
        }
        case 'inside_release': {
            return [text('It is inside the release '), code(reason.outer)]
        }
        default: {
            return unknown(reason)
        }
    }
}

function lossParts(
    reason: Extract<
        ReasonView,
        {
            kind:
                | 'changed_since_plan'
                | 'changed_while_checked'
                | 'damaged_cache'
                | 'gone'
                | 'unreadable'
        }
    >,
): Part[] {
    switch (reason.kind) {
        case 'gone': {
            return [text('The folder no longer exists')]
        }
        case 'changed_while_checked': {
            return [text('Its files changed while they were checked')]
        }
        case 'damaged_cache': {
            return [
                text('Its cache file '),
                code(reason.file),
                text(' cannot be read; delete it to plan the release again'),
            ]
        }
        case 'changed_since_plan': {
            return [text('Its files changed since its plan')]
        }
        case 'unreadable': {
            return [text('Its files cannot be read')]
        }
        default: {
            return unknown(reason)
        }
    }
}

function refusalParts(
    reason: Extract<
        ReasonView,
        {
            kind:
                | 'declined_incomplete'
                | 'duplicate_in_run'
                | 'not_replacing'
                | 'source_not_searched'
        }
    >,
): Part[] {
    switch (reason.kind) {
        case 'source_not_searched': {
            return [
                text(
                    `Its release is from ${reason.source}, which the queue does not look up`,
                ),
            ]
        }
        case 'duplicate_in_run': {
            return [text('beets would skip it as a duplicate of '), code(reason.earlier)]
        }
        case 'declined_incomplete': {
            return [text('It is incomplete')]
        }
        case 'not_replacing': {
            return [
                text('It does not replace the library album in '),
                code(reason.folder),
            ]
        }
        default: {
            return unknown(reason)
        }
    }
}

function jobParts(
    reason: Extract<ReasonView, { kind: 'closing' | 'error' | 'interrupted' | 'locked' }>,
): Part[] {
    switch (reason.kind) {
        case 'locked': {
            return [text("Another beets-manager import has the library's lock")]
        }
        case 'closing': {
            return [text('The server is stopping')]
        }
        case 'interrupted': {
            return [text('The server stopped before the import began')]
        }
        case 'error': {
            return [text('Error: '), code(reason.message)]
        }
        default: {
            return unknown(reason)
        }
    }
}

function importSkipParts(
    reason: Extract<
        ReasonView,
        { kind: 'duplicate_in_library' | 'no_planned_candidate' }
    >,
): Part[] {
    switch (reason.kind) {
        case 'no_planned_candidate': {
            const offered =
                reason.offered.length > 0 ? codes(reason.offered) : [text('none')]
            return [
                text('beets skipped it: no candidate has the release ID '),
                code(reason.release_id),
                text('; beets offered '),
                ...offered,
            ]
        }
        case 'duplicate_in_library': {
            return [
                text('beets skipped it as a duplicate: the library has '),
                ...reason.albums.flatMap((album, index) => [
                    ...(index === 0 ? [] : [text('; ')]),
                    text(libraryAlbumName(album)),
                    text(', album '),
                    num(String(album.album_id)),
                ]),
            ]
        }
        default: {
            return unknown(reason)
        }
    }
}

function libraryAlbumName(album: LibraryAlbumView): string {
    const named = `${album.artist} - ${album.album}`
    return album.year === null ? named : `${named} (${String(album.year)})`
}

function checkParts(path: string, detail: DetailView, others: number): Part[] {
    const rest =
        others > 0 ? [text(`, and ${String(others)} other ${noun(others, 'file')}`)] : []
    return [...detailParts(detail), text(' in '), code(path), ...rest]
}

function matchParts(
    failure: Extract<
        FailureView,
        {
            kind:
                | 'below_threshold'
                | 'empty_group'
                | 'no_candidates'
                | 'source_failed'
                | 'unreadable_files'
        }
    >,
): Part[] {
    switch (failure.kind) {
        case 'no_candidates': {
            return [text('No candidates')]
        }
        case 'unreadable_files': {
            return [text('beets cannot read the files: '), code(failure.error)]
        }
        case 'source_failed': {
            return [
                text('Source unavailable ('),
                ...sourceFailureParts(failure.failure),
                text(')'),
            ]
        }
        case 'empty_group': {
            return [
                text(`${failure.source} lists no releases of `),
                code(failure.group_id),
            ]
        }
        case 'below_threshold': {
            return [
                text('Best match '),
                badge(
                    percent(failure.similarity, 1),
                    failure.similarity >= failure.threshold ? 'good' : 'bad',
                ),
                text(', below the '),
                num(percent(failure.threshold, 0)),
                text(' threshold'),
            ]
        }
        default: {
            return unknown(failure)
        }
    }
}

function completenessParts(
    failure: Extract<FailureView, { kind: 'incomplete' | 'tracks_unavailable' }>,
): Part[] {
    if (failure.kind === 'tracks_unavailable') {
        return [
            text(`${failure.source} did not return the tracks (`),
            ...sourceFailureParts(failure.failure),
            text(')'),
        ]
    }
    const present = failure.tracks - failure.missing.length
    const parts = [
        num(String(present)),
        text(' of '),
        num(String(failure.tracks)),
        text(' present'),
    ]
    if (failure.unassigned === 0) {
        return parts
    }
    const files = `${String(failure.unassigned)} ${noun(failure.unassigned, 'file')}`
    const verb = failure.unassigned === 1 ? 'matches' : 'match'
    return [...parts, text(`; ${files} ${verb} no track of the release`)]
}

function libraryParts(
    failure: Extract<
        FailureView,
        { kind: 'in_library' | 'many_blocking' | 'outside_library' | 'split_album' }
    >,
): Part[] {
    switch (failure.kind) {
        case 'in_library': {
            return [text('The folder is in the library folder')]
        }
        case 'many_blocking': {
            return [
                text(
                    `${String(failure.albums.length)} library albums block it; only one can be replaced: `,
                ),
                ...codes(failure.albums.map(album => album ?? 'an album without files')),
            ]
        }
        case 'split_album': {
            return [
                ...relationParts(failure.relation, failure.album),
                text(
                    `; its files are in ${String(failure.folders)} ${noun(failure.folders, 'folder')}, so it cannot be replaced`,
                ),
            ]
        }
        case 'outside_library': {
            return [
                ...relationParts(failure.relation, failure.album),
                text('; its folder is not inside '),
                code(failure.library),
                text(', so it cannot be replaced'),
            ]
        }
        default: {
            return unknown(failure)
        }
    }
}

function relationParts(
    relation: SplitAlbumView['relation'],
    album: null | string,
): Part[] {
    const at = code(album ?? 'an album without files')
    switch (relation) {
        case 'existing': {
            return [text('The release is already in the library at '), at]
        }
        case 'duplicate': {
            return [text('beets would skip it as a duplicate of '), at]
        }
        case 'same_name': {
            return [text('An album of the same album artist and title is at '), at]
        }
        default: {
            return unknown(relation)
        }
    }
}

function sourceFailureParts(failure: SourceFailureView): Part[] {
    switch (failure.kind) {
        case 'source_error': {
            return [text(`${failure.source}: ${failure.message}`)]
        }
        case 'release_not_found': {
            return [text(`${failure.source} has no release `), code(failure.release_id)]
        }
        case 'group_unlisted': {
            return [
                text(`${failure.source} lists no releases of `),
                code(failure.group_id),
                ...(failure.error === null ? [] : [text(`: ${failure.error}`)]),
            ]
        }
        case 'no_release_groups': {
            return [text(`${failure.source} has no release groups`)]
        }
        case 'release_unread': {
            return [
                text(`${failure.source} release `),
                code(failure.release_id),
                text(`: ${failure.message ?? 'not found'}`),
            ]
        }
        default: {
            return unknown(failure)
        }
    }
}

function cutoffParts(dropDb: number, edgeHz: number): Part[] {
    const kilohertz = Number((edgeHz / HZ_PER_KHZ).toFixed(1))
    return [
        num(`${String(Math.trunc(dropDb))} dB`),
        text(' drop at '),
        num(`${String(kilohertz)} kHz`),
    ]
}

function percent(share: number, digits: number): string {
    return `${(share * PERCENT).toFixed(digits)}%`
}

function noun(count: number, singular: string): string {
    return count === 1 ? singular : `${singular}s`
}

function codes(values: readonly string[]): Part[] {
    return values.flatMap((value, index) =>
        index === 0 ? [code(value)] : [text(', '), code(value)],
    )
}

function text(value: string): Part {
    return { kind: 'text', text: value }
}

function code(value: string): Part {
    return { kind: 'code', text: value }
}

function num(value: string): Part {
    return { kind: 'num', text: value }
}

function badge(value: string, tone: Tone): Part {
    return { kind: 'badge', text: value, tone }
}

// The server sends only the kinds that its schema lists, so this is unreachable.
function unknown(value: never): never {
    throw new Error(`unknown outcome: ${JSON.stringify(value)}`)
}
