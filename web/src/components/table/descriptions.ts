import { pathText } from '../common/path'

import type { ReleaseProgress } from '../../api/events'
import type {
    FolderRow,
    Phase,
    ReleaseView,
    RunView,
} from '../../api/generated/types.gen'
import type { TableRow } from './rows'

// The most characters of a reason that a description quotes.
const REASON_LENGTH = 160

// Why no folder can be imported in each phase of an active run.
const IMPORT_BLOCKED: Readonly<Partial<Record<Phase, string>>> = {
    planning:
        'Importing is unavailable while a run plans its releases; submit or cancel its review to import more folders.',
    reviewing:
        'Importing is unavailable while a run is in review; submit or cancel it to import more folders.',
    applying:
        'Importing is unavailable while a run imports its releases; more folders can be imported after it finishes.',
}

/** Returns why no folder can be imported while `run` is active; null without one. */
export function importBlocked(run: null | RunView): null | string {
    return run === null ? null : (IMPORT_BLOCKED[run.phase] ?? null)
}

const FOLDER_STATES: Readonly<Record<FolderRow['state'], string>> = {
    accepted: 'Its cached plan passes every check, so an import imports it.',
    pending: 'A check of its cached plan has not run; an import runs it first.',
    stale: 'Its files changed since its cached plan, so an import runs every check again.',
    failed: 'A check of its cached plan failed, so an import skips it',
    rejected: 'It is not a release',
    skipped: 'It cannot be planned',
}

const STAGES: Readonly<Record<ReleaseProgress['stage'], string>> = {
    queued: 'The release waits for its turn in the run.',
    hashing:
        "The run hashes the release's files, by which the checks find their cached results.",
    checking: "The run checks the release's files.",
    scanning: "ClamAV scans the release's files for malware.",
    looking_up: 'The run looks the release up in the metadata sources.',
    preparing: 'The run prepares the album that the import creates.',
    planned: 'The release is planned.',
    importing: "The run writes the release's files into the library.",
    imported: 'The release is imported into the library.',
    skipped: 'The import skipped the release',
    error: 'The release could not be planned or imported',
}

// The explanation of each review section of a release.
const SECTIONS: Readonly<
    Record<ReleaseView['section'], (release: ReleaseView) => string>
> = {
    planning: () => STAGES.queued,
    ready: release => readyDescription(release),
    unidentified: () =>
        'No release of the metadata sources fits it; a release ID or URL identifies it.',
    failed: release => failedDescription(release),
}

/** Returns one or two sentences that explain the state that `rowStatus` labels. */
export function stateDescription(row: TableRow): string {
    const { progress, release } = row
    if (progress === null) {
        if (release === null) {
            return row.folderState === null
                ? ''
                : withReason(FOLDER_STATES[row.folderState], row.reason)
        }
        return release.section === 'planning'
            ? STAGES.queued
            : sectionDescription(release)
    }
    if (progress.stage === 'planned' && release !== null) {
        return release.section === 'planning'
            ? STAGES.preparing
            : sectionDescription(release)
    }
    const text = STAGES[progress.stage]
    return progress.stage === 'skipped' || progress.stage === 'error'
        ? withReason(text, row.reason)
        : text
}

/** Returns a reason cut to its first sentence and at most REASON_LENGTH characters. */
export function shortReason(reason: string): string {
    const [first = ''] = reason.trim().split(/(?<=\.)\s/)
    const sentence = first.replace(/\.$/, '')
    return sentence.length > REASON_LENGTH
        ? `${sentence.slice(0, REASON_LENGTH - 1).trimEnd()}…`
        : sentence
}

function sectionDescription(release: ReleaseView): string {
    return SECTIONS[release.section](release)
}

function readyDescription(release: ReleaseView): string {
    if (release.choice?.include === false) {
        return 'It passes every check, and the review skips it in the import.'
    }
    const destination = pathText(release.destination)
    const into = destination === '' ? 'the library' : destination
    const replacement = release.preview?.replacement
    const replaces =
        replacement && release.choice?.replace === true
            ? ` It replaces ${replacement.album}.`
            : ''
    return `It passes every check; the import puts it in ${into}.${replaces}`
}

function failedDescription(release: ReleaseView): string {
    const failed = release.components.find(
        component => component.outcome === 'fail' && !component.overridden,
    )
    return failed
        ? withReason(`${failed.label} failed`, failed.detail)
        : withReason('Its plan is not accepted', release.reason)
}

function withReason(text: string, reason: string): string {
    if (text.endsWith('.')) {
        return text
    }
    const short = shortReason(reason)
    return short === '' ? `${text}.` : `${text}: ${short}.`
}
