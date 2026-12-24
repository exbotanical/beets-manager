import { basePath } from './base'

/** Returns the URL of the cover image of the release `release` names. */
export function coverUrl(release: string): string {
    return `${basePath()}api/releases/${encodeURIComponent(release)}/cover`
}
