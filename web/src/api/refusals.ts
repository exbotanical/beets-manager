import type { Refusal, RefusedJobsView } from './generated/types.gen'

const REFUSALS: ReadonlySet<string> = new Set<Refusal>([
    'not_ready',
    'not_cancellable',
    'not_in_review',
    'no_choice',
])

function isRefusal(value: unknown): value is Refusal {
    return typeof value === 'string' && REFUSALS.has(value)
}

/** Returns whether `value` names the jobs whose state refused a command, and why. */
export function isRefusedJobs(value: unknown): value is RefusedJobsView {
    return (
        typeof value === 'object' &&
        value !== null &&
        'kind' in value &&
        isRefusal(value.kind) &&
        'names' in value &&
        Array.isArray(value.names) &&
        value.names.every((name: unknown) => typeof name === 'string')
    )
}

/** Returns a refusal as one short sentence that counts its releases. */
export function refusalText(refusal: RefusedJobsView): string {
    const count = refusal.names.length
    const one = count === 1
    const releases = one ? '1 release' : `${String(count)} releases`
    switch (refusal.kind) {
        case 'not_ready': {
            return `${releases} ${one ? 'is' : 'are'} not ready to import`
        }
        case 'not_cancellable': {
            return `${releases} ${one ? 'has' : 'have'} begun importing or ended`
        }
        case 'not_in_review': {
            return `${releases} ${one ? 'is' : 'are'} not in review`
        }
        case 'no_choice': {
            return `${releases} ${one ? 'has' : 'have'} no category or genres to change`
        }
        default: {
            const unknown: never = refusal.kind
            return unknown
        }
    }
}
