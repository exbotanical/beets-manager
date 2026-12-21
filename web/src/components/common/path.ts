import type { PathSegmentView } from '../../api/generated/types.gen'

/** Returns a path's segments as one text, as PathSegments shows them. */
export function pathText(segments: PathSegmentView[]): string {
    return segments.map(segment => segment.text).join('/')
}
