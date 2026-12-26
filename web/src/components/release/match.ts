import type { ComponentView, ReleaseView } from '../../api/generated/types.gen'

const MATCH = 'match'
const PERCENT = 100

/** How the detail shows a release's best candidate. */
export interface MatchFact {
    // "Match" for the release that the import uses; "Best candidate" for one that
    // fell short of the threshold.
    label: 'Best candidate' | 'Match'
    note: null | string
    // Whether "Use this release" on the best candidate changes the match.
    usable: boolean
}

/**
 * What the detail offers to match a release again. `matchable`: the match ran, so
 * an ID or a candidate can match it; a check that blocks the match blocks those too.
 * `open`: the match stops the release, so the ID form is the first thing to do.
 */
export interface MatchActions {
    matchable: boolean
    open: boolean
}

/** Returns how the best candidate of `release` shows; null without one. */
export function matchFact(
    release: Pick<ReleaseView, 'components' | 'match_state'>,
): MatchFact | null {
    switch (release.match_state) {
        case null: {
            return null
        }
        case 'matched': {
            return { label: 'Match', note: null, usable: false }
        }
        case 'chosen': {
            return { label: 'Match', note: 'chosen by ID', usable: false }
        }
        case 'below_threshold': {
            const threshold = thresholdOf(matchComponent(release.components))
            return {
                label: 'Best candidate',
                note: threshold === null ? null : `below the ${threshold} threshold`,
                usable: true,
            }
        }
        default: {
            const never: never = release.match_state
            return never
        }
    }
}

/** Returns what the detail offers to match `release` again. */
export function matchActions(release: Pick<ReleaseView, 'components'>): MatchActions {
    const outcome = matchComponent(release.components)?.outcome ?? null
    switch (outcome) {
        case 'pass': {
            return { matchable: true, open: false }
        }
        case 'fail': {
            return { matchable: true, open: true }
        }
        case 'blocked':
        case 'not_run':
        case null: {
            return { matchable: false, open: false }
        }
        default: {
            const never: never = outcome
            return never
        }
    }
}

function matchComponent(components: readonly ComponentView[]): ComponentView | null {
    return components.find(component => component.name === MATCH) ?? null
}

function thresholdOf(component: ComponentView | null): null | string {
    const failure = component?.failure
    return failure?.kind === 'below_threshold'
        ? `${(failure.threshold * PERCENT).toFixed(0)}%`
        : null
}
