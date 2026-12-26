import { plainText } from '../common/parts'
import { pathText } from '../common/path'
import {
    failureParts,
    reasonLines,
    reasonLineText,
    replacedName,
} from '../release/outcomes'

import { jobState, REVIEW_STATES } from './rows'

import type { JobState } from '../../api/events'
import type { FolderRow, JobSummary, ReasonView } from '../../api/generated/types.gen'
import type { TableRow } from './rows'

// The most characters of a reason that a description quotes.
const REASON_LENGTH = 160

const FOLDER_STATES: Readonly<Record<FolderRow['state'], string>> = {
    accepted: 'Its cached checks pass; queue it to review it.',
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
    // A review state whose job's summary has not arrived yet.
    ready: 'It passes every check; its detail loads.',
    unidentified: 'No release of the metadata sources fits it; its detail loads.',
    failed: 'A check failed; its detail loads.',
    import_queued: 'The job waits for its turn to import',
    importing: "The import writes the release's files into the library.",
    imported: 'The release is imported into the library.',
    skipped: 'The import skipped the release',
    error: 'The release could not be planned or imported',
    cancelled: 'The job was cancelled',
}

// The explanation of each review section of a job's release.
const SECTIONS: Readonly<Record<JobSummary['section'], (job: JobSummary) => string>> = {
    planning: () => STATES.queued,
    ready: job => readyDescription(job),
    unidentified: () =>
        'No release of the metadata sources fits it; a release ID or URL identifies it.',
    failed: job => failedDescription(job),
}

/** Returns one or two sentences that explain the state that `rowStatus` labels. */
export function stateDescription(row: TableRow): string {
    const state = jobState(row)
    if (state === null || row.job === null) {
        return row.folderState === null
            ? ''
            : withReason(FOLDER_STATES[row.folderState], reasonText(row.reason))
    }
    // The progress can reach a review state before the job's summary leaves planning.
    if (REVIEW_STATES.has(state) && row.job.section !== 'planning') {
        return SECTIONS[row.job.section](row.job)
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

function readyDescription(job: JobSummary): string {
    const destination = pathText(job.destination)
    const into = destination === '' ? 'the library' : destination
    const replaces = job.replacement
        ? ` It replaces ${replacedName(job.replacement)}.`
        : ''
    return `It passes every check; importing it into the library puts it in ${into}.${replaces}`
}

function failedDescription(job: JobSummary): string {
    const reason = job.release_reason
    const failed =
        reason?.kind === 'not_accepted'
            ? reason.stoppers.find(stopper => stopper.outcome === 'fail')
            : undefined
    return failed
        ? withReason(
              `${failed.label} failed`,
              failed.failure ? plainText(failureParts(failed.failure)) : '',
          )
        : withReason('Its plan is not accepted', reasonText(reason))
}

/** Returns a reason as one line of text: each line's label and facts, joined. */
export function reasonText(reason: null | ReasonView): string {
    return reason === null ? '' : reasonLines(reason).map(reasonLineText).join('; ')
}

function withReason(text: string, reason: string): string {
    if (text.endsWith('.')) {
        return text
    }
    const short = shortReason(reason)
    return short === '' ? `${text}.` : `${text}: ${short}.`
}
