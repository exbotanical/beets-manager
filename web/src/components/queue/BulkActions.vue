<script setup lang="ts">
import { ToolbarButton, ToolbarRoot } from 'reka-ui'

import ActionButton from '../common/ActionButton.vue'

// The bar of the selection: its count, Select all matching, Clear, and Edit, which
// shows the bulk editor of the selected releases in review in place of a detail.
defineProps<{ count: number; editable: number; editing: boolean }>()
const emit = defineEmits<{ selectMatching: []; clear: []; edit: [] }>()
</script>

<template>
    <ToolbarRoot
        class="bulkbar"
        :aria-label="`Actions for ${count} selected releases`"
        data-test="bulk-actions"
    >
        <p class="bulk-count">
            <span class="num">{{ count }}</span> selected
        </p>
        <div class="bulk-actions">
            <ActionButton
                toolbar
                test="bulk-edit"
                :enabled="editable >= 2 && !editing"
                :reason="
                    editing
                        ? 'The bulk editor is open.'
                        : 'Select two or more releases that are ready, unidentified, or failed to edit them at once.'
                "
                @act="emit('edit')"
            >
                Edit {{ editable }} selected
            </ActionButton>
            <ToolbarButton
                class="btn btn-bulk"
                data-test="bulk-select-matching"
                @click="emit('selectMatching')"
            >
                Select all matching
            </ToolbarButton>
            <ToolbarButton
                class="btn btn-bulk"
                data-test="bulk-clear"
                @click="emit('clear')"
            >
                Clear
            </ToolbarButton>
        </div>
    </ToolbarRoot>
</template>
