import type { AppearanceMode } from '../../api/generated/types.gen'

export type ColorScheme = 'dark' | 'light'

/** The operating system's colour preference, and its changes. */
export interface DarkPreference {
    readonly dark: boolean
    watch: (listener: (dark: boolean) => void) => () => void
}

/** Returns the scheme that `mode` applies: its own, or the system's for `system`. */
export function resolveScheme(mode: AppearanceMode, prefersDark: boolean): ColorScheme {
    if (mode !== 'system') {
        return mode
    }
    return prefersDark ? 'dark' : 'light'
}

export function systemDarkPreference(): DarkPreference {
    const query = globalThis.matchMedia('(prefers-color-scheme: dark)')
    return {
        get dark() {
            return query.matches
        },
        watch(listener) {
            const changed = (event: MediaQueryListEvent): void => {
                listener(event.matches)
            }
            query.addEventListener('change', changed)
            return () => {
                query.removeEventListener('change', changed)
            }
        },
    }
}
