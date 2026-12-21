import type { InjectionKey, Ref } from 'vue'

import { inject } from 'vue'

import type {
    EditValue,
    SettingProblemView,
    SettingsEdit,
} from '../../api/generated/types.gen'
import type { SectionState } from './sections'

/** What every section and field of the Settings form shares. */
export interface SettingsForm {
    // The pending edits, by editKey of their paths.
    edits: Readonly<Ref<ReadonlyMap<string, SettingsEdit>>>
    // The validation errors of the last save that was refused.
    problems: Readonly<Ref<readonly SettingProblemView[]>>
    sections: SectionState
    // Records an edit; a null value removes the key from config.toml.
    change: (path: string[], value: EditValue | null) => void
    // Drops the pending edits of a key, and of every key within it.
    discard: (path: string[]) => void
}

export const SETTINGS_FORM: InjectionKey<SettingsForm> = Symbol('settings form')

export function useSettingsForm(): SettingsForm {
    const form = inject(SETTINGS_FORM)
    if (!form) {
        throw new Error('a Settings field was expected inside the Settings form')
    }
    return form
}
