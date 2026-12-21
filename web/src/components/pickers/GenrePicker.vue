<script setup lang="ts">
import {
    ComboboxAnchor,
    ComboboxContent,
    ComboboxInput,
    ComboboxItem,
    ComboboxPortal,
    ComboboxRoot,
    TagsInputInput,
    TagsInputItem,
    TagsInputItemDelete,
    TagsInputItemText,
    TagsInputRoot,
} from 'reka-ui'
import { computed, ref } from 'vue'

import AppIcon from '../common/AppIcon.vue'

import type { GenreOption, ProposalView } from '../../api/generated/types.gen'

const props = defineProps<{
    modelValue: string[]
    options: GenreOption[]
    proposals: ProposalView[]
}>()
const emit = defineEmits<{
    'update:modelValue': [genres: string[]]
    'add': [genre: string]
    'setCategory': [category: string]
}>()

const query = ref('')
const known = computed(
    () => new Set(props.options.map(option => option.name.toLowerCase())),
)
const matching = computed(() => {
    const text = query.value.toLowerCase()
    return props.options.filter(
        option =>
            option.name.toLowerCase().includes(text) &&
            !props.modelValue.includes(option.name),
    )
})
const sources = computed(
    () => new Map(props.proposals.map(proposal => [proposal.value, proposal.source])),
)
const categories = computed(() =>
    props.options.filter(
        option => option.category !== null && props.modelValue.includes(option.name),
    ),
)

function changed(genres: string[]): void {
    query.value = ''
    for (const genre of genres) {
        if (!known.value.has(genre.toLowerCase())) {
            emit('add', genre)
        }
    }
    emit('update:modelValue', genres)
}

function asText(value: unknown): string {
    return typeof value === 'string' ? value : String(value)
}

function chosen(values: unknown): void {
    changed(Array.isArray(values) ? values.map(asText) : [])
}
</script>

<template>
    <div class="field genres">
        <ComboboxRoot
            :model-value="modelValue"
            multiple
            ignore-filter
            @update:model-value="chosen"
        >
            <ComboboxAnchor>
                <TagsInputRoot
                    v-slot="{ modelValue: tags }"
                    class="chips-input"
                    :model-value="modelValue"
                    delimiter=""
                    add-on-blur
                    @update:model-value="chosen"
                >
                    <TagsInputItem
                        v-for="tag in tags"
                        :key="asText(tag)"
                        :value="tag"
                        class="chip"
                    >
                        <TagsInputItemText />
                        <small v-if="sources.get(asText(tag))" class="chip-source">
                            ({{ sources.get(asText(tag)) }})</small
                        >
                        <TagsInputItemDelete class="chip-remove" aria-label="Remove"
                            ><AppIcon name="close"
                        /></TagsInputItemDelete>
                    </TagsInputItem>
                    <ComboboxInput v-model="query" as-child>
                        <TagsInputInput placeholder="Genres" aria-label="Genres" />
                    </ComboboxInput>
                </TagsInputRoot>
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
                        :key="option.name"
                        :value="option.name"
                        class="option"
                    >
                        {{ option.name
                        }}<small v-if="option.category"> ({{ option.category }})</small>
                    </ComboboxItem>
                </ComboboxContent>
            </ComboboxPortal>
        </ComboboxRoot>
        <div v-if="categories.length > 0" class="suggestions">
            <button
                v-for="option in categories"
                :key="option.name"
                type="button"
                class="chip chip-suggest"
                data-test="set-category"
                @click="emit('setCategory', option.category ?? '')"
            >
                <AppIcon name="plus" />Set category to {{ option.category }}
            </button>
        </div>
    </div>
</template>
