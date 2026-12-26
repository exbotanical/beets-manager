import {
    INCOMPLETE,
    INFECTED,
    LONG,
    OVERRIDABLE,
    READY,
    REPLACING,
    UNIDENTIFIED,
} from './names.ts'

// The expected behaviour of a release's detail in each review state, written apart
// from the app's code so that a wrong rule in the app fails here. Each row is a
// fixture release of tests/interfaces/web/fixtures.py once it is planned.

/**
 * What the detail offers: each action is one control that changes the job.
 * `use-match` and `use-other` are "Use this release" on the best candidate and on
 * another; `identify` is the ID form, open, or behind `match-another`.
 */
export type Action =
    | 'category'
    | 'describe'
    | 'genres'
    | 'identify'
    | 'match-another'
    | 'replace'
    | 'rerun-all'
    | 'use-match'
    | 'use-other'
    | `override:${string}`
    | `rerun:${string}`

export interface ReviewRow {
    release: string
    section: 'failed' | 'ready' | 'unidentified'
    // The label of the best candidate and the note beside it; null without one.
    match: null | { label: 'Best candidate' | 'Match'; note: null | string }
    // How many candidates other than the best the detail lists.
    others: number
    actions: readonly Action[]
}

// Every check of a plan, in the plan's order; each has its own re-run button.
export const CHECKS = [
    'malware',
    'content',
    'decode',
    'flac',
    'transcode',
    'type',
    'match',
    'completeness',
    'library',
] as const

const RERUNS: readonly Action[] = [
    'rerun-all',
    ...CHECKS.map((check): Action => `rerun:${check}`),
]
const CHOICE: readonly Action[] = ['category', 'genres']

export const REVIEW_ROWS: readonly ReviewRow[] = [
    {
        release: READY,
        section: 'ready',
        match: { label: 'Match', note: null },
        others: 2,
        actions: ['use-other', 'match-another', ...RERUNS, ...CHOICE],
    },
    {
        release: REPLACING,
        section: 'ready',
        match: { label: 'Match', note: null },
        others: 2,
        actions: ['use-other', 'match-another', ...RERUNS, ...CHOICE, 'replace'],
    },
    {
        release: UNIDENTIFIED,
        section: 'unidentified',
        match: { label: 'Best candidate', note: 'below the 75% threshold' },
        others: 2,
        actions: ['use-match', 'use-other', 'identify', 'describe', ...RERUNS],
    },
    {
        release: INCOMPLETE,
        section: 'failed',
        match: { label: 'Match', note: null },
        others: 2,
        actions: ['use-other', 'match-another', ...RERUNS, 'override:completeness'],
    },
    {
        release: OVERRIDABLE,
        section: 'failed',
        match: { label: 'Match', note: null },
        others: 2,
        actions: ['use-other', 'match-another', ...RERUNS, 'override:decode'],
    },
    {
        // Malware blocks the match, so neither an ID nor a candidate can match it.
        release: INFECTED,
        section: 'failed',
        match: null,
        others: 0,
        actions: [...RERUNS],
    },
    {
        // Its content check blocks the match; its other failures take overrides.
        release: LONG,
        section: 'failed',
        match: null,
        others: 0,
        actions: [...RERUNS, 'override:decode', 'override:flac'],
    },
]
