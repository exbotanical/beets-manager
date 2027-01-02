<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'

import { systemDarkPreference } from './lib/theme/appearance'
import { useRefresh } from './lib/theme/useRefresh'
import { useTheme } from './lib/theme/useTheme'
import { useAppearance } from './queries/appearance'

const appearance = useAppearance()
const sheet = document.querySelector('link#theme')
useTheme(
    appearance.data,
    systemDarkPreference(),
    document.documentElement,
    sheet instanceof HTMLLinkElement ? sheet : null,
)
useRefresh(() => {
    void appearance.refetch()
}, globalThis)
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
    </header>
    <main id="main" class="page">
        <RouterView v-if="appearance.status.value !== 'pending'" />
    </main>
</template>
