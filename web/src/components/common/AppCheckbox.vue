<script setup lang="ts">
import { CheckboxRoot } from 'reka-ui'

// A checkbox that is checked, unchecked, or indeterminate while some of what it
// stands for is chosen. A click asks the owner to change it and passes the click, so
// that a shift-click can choose a range; the slot labels it.
withDefaults(defineProps<{ checked: 'indeterminate' | boolean; disabled?: boolean }>(), {
    disabled: false,
})
const emit = defineEmits<{ toggle: [event: MouseEvent] }>()
</script>

<template>
    <CheckboxRoot
        class="checkbox"
        :model-value="checked"
        :disabled="disabled"
        @click="(event: MouseEvent) => emit('toggle', event)"
    >
        <span class="checkbox-box" aria-hidden="true" /><slot />
    </CheckboxRoot>
</template>
