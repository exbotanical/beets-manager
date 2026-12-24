<script setup lang="ts">
import { SwitchRoot, SwitchThumb } from 'reka-ui'
import { ref } from 'vue'

import type { ComponentView } from '../../api/generated/types.gen'

const props = defineProps<{ component: ComponentView }>()
const emit = defineEmits<{ override: [enabled: boolean, justification: string] }>()

const justification = ref(
    props.component.justification || props.component.suggestion || '',
)

function toggled(enabled: boolean): void {
    emit(
        'override',
        enabled,
        props.component.control === 'justify' ? justification.value : '',
    )
}
</script>

<template>
    <div class="override">
        <template v-if="component.control === 'justify'">
            <label class="switch-label">
                Import anyway
                <SwitchRoot
                    :model-value="component.overridden"
                    class="switch"
                    @update:model-value="toggled"
                >
                    <SwitchThumb class="switch-thumb" />
                </SwitchRoot>
            </label>
            <input
                v-model="justification"
                class="input"
                type="text"
                aria-label="Justification"
                placeholder="Why the failure is acceptable"
                :disabled="component.overridden"
            />
        </template>
        <label v-else-if="component.control === 'incomplete'" class="switch-label">
            Import incomplete
            <SwitchRoot
                :model-value="component.overridden"
                class="switch"
                @update:model-value="toggled"
            >
                <SwitchThumb class="switch-thumb" />
            </SwitchRoot>
        </label>
    </div>
</template>
