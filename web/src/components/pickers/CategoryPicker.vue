<script setup lang="ts">
import {
    ComboboxAnchor,
    ComboboxContent,
    ComboboxInput,
    ComboboxItem,
    ComboboxPortal,
    ComboboxRoot,
} from 'reka-ui'
import { computed, ref, watch } from 'vue'

import type { ProposalView } from '../../api/generated/types.gen'

const props = withDefaults(
    defineProps<{
        modelValue: string
        options: string[]
        proposal: null | ProposalView
        placeholder?: string
    }>(),
    { placeholder: 'Category' },
)
const emit = defineEmits<{ 'update:modelValue': [category: string] }>()

const query = ref(props.modelValue)
// The category last sent or received. Reka writes it back into the input when the
// list closes, and a blur after a choice sends nothing.
const sent = ref(props.modelValue)
const open = ref(false)
// The option that Reka highlights, which Enter chooses while it is listed.
const highlighted = ref<null | string>(null)
watch(
    () => props.modelValue,
    value => {
        query.value = value
        sent.value = value
    },
)
const matching = computed(() =>
    props.options.filter(option =>
        option.toLowerCase().includes(query.value.toLowerCase()),
    ),
)

function send(category: string): void {
    if (category !== '' && category !== sent.value) {
        sent.value = category
        emit('update:modelValue', category)
    }
}

function chosen(value: unknown): void {
    if (typeof value === 'string') {
        query.value = value
        send(value)
    }
}

function highlight(item: undefined | { value: unknown }): void {
    highlighted.value = typeof item?.value === 'string' ? item.value : null
}

// Focus that moves into the list is a click on an option, which Reka chooses.
function left(event: FocusEvent): void {
    const next = event.relatedTarget
    if (!(next instanceof Element && next.closest('[role=listbox]') !== null)) {
        send(query.value.trim())
    }
}

// Enter on a listed, highlighted option is Reka's choice; otherwise it takes the text.
function entered(): void {
    const option = highlighted.value
    if (!(open.value && option !== null && matching.value.includes(option))) {
        send(query.value.trim())
    }
}
</script>

<template>
    <ComboboxRoot
        v-model:open="open"
        :model-value="sent"
        ignore-filter
        @update:model-value="chosen"
        @highlight="highlight"
    >
        <ComboboxAnchor class="combo">
            <ComboboxInput
                v-model="query"
                aria-label="Category"
                :placeholder="placeholder"
                @keydown.enter="entered"
                @blur="left"
            />
        </ComboboxAnchor>
        <ComboboxPortal>
            <ComboboxContent
                class="listbox"
                position="popper"
                align="start"
                :side-offset="4"
            >
                <ComboboxItem
                    v-for="option in matching"
                    :key="option"
                    :value="option"
                    class="option"
                >
                    {{ option }}
                </ComboboxItem>
            </ComboboxContent>
        </ComboboxPortal>
    </ComboboxRoot>
    <small v-if="proposal?.value" class="field-source"
        >proposed: {{ proposal.value }} ({{ proposal.source }})</small
    >
</template>
