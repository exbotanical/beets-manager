/** Returns the URL of the cover image of the release `release` names. */
export function coverUrl(release: string): string {
    return `/api/releases/${encodeURIComponent(release)}/cover`
}
