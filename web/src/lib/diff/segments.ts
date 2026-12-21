import { diffChars } from 'diff'

/** A run of characters that two texts share, or that only one of them has. */
export interface Segment {
    text: string
    kind: 'added' | 'removed' | 'same'
}

/** Returns the character differences of `after` from `before`, in order. */
export function charSegments(before: string, after: string): Segment[] {
    return diffChars(before, after).map(change => ({
        text: change.value,
        kind: change.added ? 'added' : change.removed ? 'removed' : 'same',
    }))
}
