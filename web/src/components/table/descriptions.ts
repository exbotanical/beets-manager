import { plainText } from '../common/parts'
import { pathText } from '../common/path'
import { failureParts, reasonLines, replacedName } from '../release/outcomes'

import { jobState, REVIEW_STATES } from './rows'

import type { JobState } from '../../api/events'
import type { FolderRow, ReasonView, ReleaseView } from '../../api/generated/types.gen'
import type { TableRow } from './rows'

// The most characters of a reason that a description quotes.
const REASON_LENGTH = 160

const FOLDER_STATES: Readonly<Record<FolderRow['state'], string>> = {
    accepted: 'Its cached plan passes every check, so once queued it is ready to review.',
    pending: 'A check of its cached plan has not run; queueing the folder runs it.',
    stale: 'Its files changed since its cached plan, so queueing the folder runs every check again.',
    failed: 'A check of its cached plan failed, so its review shows the failure',
    rejected: 'It is not a release',
    skipped: 'It cannot be planned',
}

const STATES: Readonly<Record<JobState, string>> = {
    queued: 'The job waits for its turn to plan.',
    hashing:
        "The job hashes the release's files, by which the checks find their cached results.",
    checking: "The job checks the release's files.",
    scanning: "ClamAV scans the release's files for malware.",
    looking_up:
        'The job looks the release up in the metadata sources, one job at a time.',
    preparing: 'The job prepares the album that the import creates.',
    ready: '',
    unidentified: '',
    failed: '',
    import_queued: 'The job waits for its turn to import',
    importing: "The import writes the release's files into the library.",
    imported: 'The release is imported into the library.',
    skipped: 'The import skipped the release',
    error: 'The release could not be planned or imported',
    cancelled: 'The job was cancelled',
}

// The explanation of each review section of a release.
const SECTIONS: Readonly<
    Record<ReleaseView['section'], (release: ReleaseView) => string>
> = {
    planning: () => STATES.queued,
    ready: release => readyDescription(release),
    unidentified: () =>
        'No release of the metadata sources fits it; a release ID or URL identifies it.',
    failed: release => failedDescription(release),
}

/** Returns one or two sentences that explain the state that `rowStatus` labels. */
export function stateDescription(row: TableRow): string {
    const state = jobState(row)
    if (state === null || row.job === null) {
        return row.folderState === null
            ? ''
            : withReason(FOLDER_STATES[row.folderState], reasonText(row.reason))
    }
    if (REVIEW_STATES.has(state)) {
        return SECTIONS[row.job.release.section](row.job.release)
    }
    return withReason(STATES[state], reasonText(row.reason))
}

/** Returns a reason cut to its first sentence and at most REASON_LENGTH characters. */
export function shortReason(reason: string): string {
    const [first = ''] = reason.trim().split(/(?<=\.)\s/)
    const sentence = first.replace(/\.$/, '')
    return sentence.length > REASON_LENGTH
        ? `${sentence.slice(0, REASON_LENGTH - 1).trimEnd()}…`
        : sentence
}

function readyDescription(release: ReleaseView): string {
    const destination = pathText(release.destination)
    const into = destination === '' ? 'the library' : destination
    const replacement = release.preview?.replacement
    const replaces =
        replacement && release.choice?.replace === true
            ? ` It replaces ${replacedName(replacement)}.`
            : ''
    return `It passes every check; importing it into the library puts it in ${into}.${replaces}`
}

function failedDescription(release: ReleaseView): string {
    const failed = release.components.find(
        component => component.outcome === 'fail' && !component.overridden,
    )
    return failed
        ? withReason(
              `${failed.label} failed`,
              failed.failure ? plainText(failureParts(failed.failure)) : '',
          )
        : withReason('Its plan is not accepted', reasonText(release.reason))
}

/** Returns a reason as one line of text: each line's label and facts, joined. */
export function reasonText(reason: null | ReasonView): string {
    return reason === null
        ? ''
        : reasonLines(reason)
              .map(
                  line =>
                      (line.label === null ? '' : `${line.label}: `) +
                      plainText(line.parts),
              )
              .join('; ')
}

function withReason(text: string, reason: string): string {
    if (text.endsWith('.')) {
        return text
    }
    const short = shortReason(reason)
    return short === '' ? `${text}.` : `${text}: ${short}.`
}
