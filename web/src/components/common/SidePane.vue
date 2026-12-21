<script setup lang="ts">
import { DialogContent, DialogPortal, DialogRoot } from 'reka-ui'

// The pane beside the table, or, as a `sheet`, a non-modal dialog that slides over
// the table's right side; the table keeps its keys and its clicks either way.
defineProps<{ open: boolean; sheet: boolean; label: string; test: string }>()
const emit = defineEmits<{ close: [] }>()

function changed(open: boolean): void {
    if (!open) {
        emit('close')
    }
}
</script>

<template>
    <DialogRoot v-if="sheet" :open="open" :modal="false" @update:open="changed">
        <DialogPortal>
            <DialogContent
                class="detail-pane detail-sheet"
                data-sheet
                :aria-label="label"
                :aria-labelledby="undefined"
                :aria-describedby="undefined"
                :data-test="test"
                @open-auto-focus.prevent
                @close-auto-focus.prevent
                @interact-outside.prevent
            >
                <slot />
            </DialogContent>
        </DialogPortal>
    </DialogRoot>
    <aside v-else-if="open" class="detail-pane" :aria-label="label" :data-test="test">
        <slot />
    </aside>
</template>
