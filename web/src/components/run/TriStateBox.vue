<script setup lang="ts">
import type { TriState } from './bulk'

// A checkbox that is checked, mixed, or unchecked, as the WAI-ARIA checkbox pattern
// describes; a click asks the owner to change it.
defineProps<{ state: TriState }>()
const emit = defineEmits<{ toggle: [] }>()

const CHECKED: Readonly<Record<TriState, 'false' | 'mixed' | 'true'>> = {
    all: 'true',
    some: 'mixed',
    none: 'false',
}
</script>

<template>
    <button
        type="button"
        role="checkbox"
        class="tristate"
        :aria-checked="CHECKED[state]"
        @click="emit('toggle')"
    >
        <span class="tristate-box" aria-hidden="true" /><slot />
    </button>
</template>
