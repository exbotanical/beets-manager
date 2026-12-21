import type { Appearance, Theme } from '../../api/generated/types.gen'

export type ColorScheme = 'dark' | 'light'

/** The local-storage key of this browser's light or dark choice. */
export const APPEARANCE_KEY = 'beets-manager.appearance'
export const DEFAULT_THEME: Theme = 'studio'

/** The operating system's colour preference, and its changes. */
export interface DarkPreference {
    readonly dark: boolean
    watch: (listener: (dark: boolean) => void) => () => void
}

export function isColorScheme(value: null | string): value is ColorScheme {
    return value === 'light' || value === 'dark'
}

/** Returns this browser's stored choice, or null when it has none. */
export function storedScheme(storage: Pick<Storage, 'getItem'>): ColorScheme | null {
    const value = storage.getItem(APPEARANCE_KEY)
    return isColorScheme(value) ? value : null
}

/** Returns the scheme that applies: the browser's choice, then config.toml's, then the system's. */
export function resolveScheme(
    appearance: Appearance,
    stored: ColorScheme | null,
    prefersDark: boolean,
): ColorScheme {
    if (stored !== null) {
        return stored
    }
    if (appearance !== 'system_default') {
        return appearance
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
