<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { computed, ref } from 'vue'

import { ApiError } from '../../api/client'
import { putAppearance } from '../../api/generated/sdk.gen'
import { useAppearance } from '../../queries/appearance'

import type {
    AppearanceMode,
    AppearanceUpdate,
    ThemeView,
} from '../../api/generated/types.gen'

// The mode and the theme of the selection file, which a change saves at once.
const MODES: readonly (readonly [AppearanceMode, string])[] = [
    ['system', 'System'],
    ['light', 'Light'],
    ['dark', 'Dark'],
]

const appearance = useAppearance()
const queryCache = useQueryCache()
const refused = ref<null | string>(null)
const view = computed(() => appearance.data.value?.view)
const warnings = computed(() =>
    (view.value?.themes ?? []).flatMap(theme =>
        theme.warnings.map(warning => `${theme.name}: ${warning}`),
    ),
)

function themeLabel(theme: ThemeView): string {
    return theme.valid ? theme.name : `${theme.name} (invalid: ${theme.error ?? ''})`
}

function selectedValue(event: Event): string {
    return event.target instanceof HTMLSelectElement ? event.target.value : ''
}

async function selectMode(event: Event): Promise<void> {
    const value = selectedValue(event)
    const mode = MODES.find(([each]) => each === value)?.[0]
    if (mode) {
        await select({ mode })
    }
}

async function selectTheme(event: Event): Promise<void> {
    await select({ theme: selectedValue(event) })
}

async function select(update: AppearanceUpdate): Promise<void> {
    refused.value = null
    try {
        await putAppearance({ body: update, throwOnError: true })
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
    }
    await queryCache.invalidateQueries({ key: ['appearance'] })
}
</script>

<template>
    <div class="appearance-picker" data-test="appearance-picker">
        <div class="setting">
            <div class="setting-meta">
                <label class="setting-label" for="selection-mode">Mode</label>
                <p class="setting-help">
                    System follows the operating system's colour preference. A change
                    applies at once.
                </p>
            </div>
            <div class="setting-control">
                <select
                    id="selection-mode"
                    class="input"
                    :value="view?.mode"
                    :disabled="!view"
                    @change="selectMode"
                >
                    <option v-for="[mode, label] in MODES" :key="mode" :value="mode">
                        {{ label }}
                    </option>
                </select>
            </div>
        </div>
        <div class="setting">
            <div class="setting-meta">
                <label class="setting-label" for="selection-theme">Selected theme</label>
                <p class="setting-help">
                    Applies at once in place of Theme; an invalid theme shows why and
                    cannot be selected.
                </p>
            </div>
            <div class="setting-control">
                <select
                    id="selection-theme"
                    class="input"
                    :value="view?.theme"
                    :disabled="!view"
                    @change="selectTheme"
                >
                    <option
                        v-for="theme in view?.themes ?? []"
                        :key="theme.id"
                        :value="theme.id"
                        :disabled="!theme.valid"
                    >
                        {{ themeLabel(theme) }}
                    </option>
                </select>
                <ul
                    v-if="warnings.length > 0"
                    class="setting-help"
                    data-test="theme-warnings"
                >
                    <li v-for="warning in warnings" :key="warning">{{ warning }}</li>
                </ul>
                <p v-if="refused" class="error" role="alert" data-test="appearance-error">
                    {{ refused }}
                </p>
            </div>
        </div>
    </div>
</template>
