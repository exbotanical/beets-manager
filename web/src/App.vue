<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { RouterLink, RouterView } from 'vue-router'

import AppTooltip from './components/common/AppTooltip.vue'
import { shortcutOf } from './lib/keys/shortcuts'
import { systemDarkPreference } from './lib/theme/appearance'
import { useTheme } from './lib/theme/useTheme'
import { useAppearance } from './queries/appearance'

const appearance = useAppearance()
const theme = useTheme(
    appearance.data,
    systemDarkPreference(),
    globalThis.localStorage,
    document.documentElement,
)

function pressed(event: KeyboardEvent): void {
    if (shortcutOf(event) === 'toggle-appearance') {
        event.preventDefault()
        theme.toggle()
    }
}

onMounted(() => {
    globalThis.addEventListener('keydown', pressed)
})
onUnmounted(() => {
    globalThis.removeEventListener('keydown', pressed)
})
</script>

<template>
    <a class="skip" href="#main">Skip to content</a>
    <header class="appbar">
        <RouterLink class="brand" to="/">
            <span class="brand-mark" aria-hidden="true" />
            <span class="brand-name">beets-manager</span>
        </RouterLink>
        <nav class="tabs" aria-label="Views">
            <RouterLink to="/">Downloads</RouterLink>
            <RouterLink to="/settings">Settings</RouterLink>
        </nav>
        <AppTooltip text="Shortcut" :keys="['⇧D']">
            <button
                type="button"
                class="btn btn-ghost theme-toggle"
                data-test="appearance-toggle"
                aria-keyshortcuts="Shift+D"
                @click="theme.toggle()"
            >
                Appearance: {{ theme.scheme.value }}
            </button>
        </AppTooltip>
    </header>
    <main id="main" class="page">
        <RouterView v-if="appearance.status.value !== 'pending'" />
    </main>
</template>
