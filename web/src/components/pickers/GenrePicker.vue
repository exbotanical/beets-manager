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
import ButtonTip from '../common/ButtonTip.vue'

import { moved } from './order'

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
// The index of the chip that is dragged.
const dragged = ref<null | number>(null)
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

/** Moves the genre at `from` to `to`; the order of the genres is the applied order. */
function move(from: number, to: number): void {
    const next = moved(props.modelValue, from, to)
    if (next.some((genre, index) => genre !== props.modelValue[index])) {
        emit('update:modelValue', next)
    }
}

function dropped(to: number): void {
    if (dragged.value !== null) {
        move(dragged.value, to)
    }
    dragged.value = null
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
                        v-for="(tag, index) in tags"
                        :key="asText(tag)"
                        :value="tag"
                        class="chip"
                        draggable="true"
                        :data-test="`genre-chip-${asText(tag)}`"
                        @dragstart="dragged = index"
                        @dragover.prevent
                        @drop.prevent="dropped(index)"
                        @keydown.alt.up.prevent="move(index, index - 1)"
                        @keydown.alt.down.prevent="move(index, index + 1)"
                    >
                        <TagsInputItemText />
                        <small v-if="sources.get(asText(tag))" class="chip-source">
                            ({{ sources.get(asText(tag)) }})</small
                        >
                        <ButtonTip text="Move earlier" :keys="['Alt', '↑']">
                            <button
                                type="button"
                                class="chip-move"
                                aria-keyshortcuts="Alt+ArrowUp"
                                :aria-label="`Move ${asText(tag)} earlier`"
                                :disabled="index === 0"
                                @click="move(index, index - 1)"
                            >
                                <AppIcon name="arrow-left" />
                            </button>
                        </ButtonTip>
                        <ButtonTip text="Move later" :keys="['Alt', '↓']">
                            <button
                                type="button"
                                class="chip-move"
                                aria-keyshortcuts="Alt+ArrowDown"
                                :aria-label="`Move ${asText(tag)} later`"
                                :disabled="index === tags.length - 1"
                                @click="move(index, index + 1)"
                            >
                                <AppIcon name="arrow" />
                            </button>
                        </ButtonTip>
                        <ButtonTip text="Remove">
                            <TagsInputItemDelete class="chip-remove" aria-label="Remove"
                                ><AppIcon name="close"
                            /></TagsInputItemDelete>
                        </ButtonTip>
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
