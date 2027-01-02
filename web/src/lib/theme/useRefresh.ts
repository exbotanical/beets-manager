import { onScopeDispose } from 'vue'

/** How often the page reads the appearance again, in milliseconds. */
export const REFRESH_MS = 30_000

/** Calls `refresh` each time `target` gains the focus and every `REFRESH_MS`. */
export function useRefresh(
    refresh: () => void,
    target: Pick<EventTarget, 'addEventListener' | 'removeEventListener'>,
): void {
    target.addEventListener('focus', refresh)
    const timer = setInterval(refresh, REFRESH_MS)
    onScopeDispose(() => {
        target.removeEventListener('focus', refresh)
        clearInterval(timer)
    })
}
