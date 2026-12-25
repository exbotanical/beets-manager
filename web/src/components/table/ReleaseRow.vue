<script setup lang="ts">
import AppCheckbox from '../common/AppCheckbox.vue'
import CoverImage from '../common/CoverImage.vue'
import EncodingBadge from '../common/EncodingBadge.vue'
import TruncatedText from '../common/TruncatedText.vue'
import ReasonList from '../release/ReasonList.vue'

import RowState from './RowState.vue'

import type { TableRow } from './rows'

defineProps<{
    row: TableRow
    selectable: boolean
    selected: boolean
    current: boolean
    // Whether the detail pane shows the row's release.
    opened?: boolean
}>()
const emit = defineEmits<{ select: [event: MouseEvent]; name: [] }>()
</script>

<template>
    <tr
        class="frow"
        :data-test="`row-${row.id}`"
        :data-row-id="row.id"
        :data-selected="selected || undefined"
        :aria-current="current ? 'true' : undefined"
        :data-opened="opened || undefined"
        :tabindex="current ? 0 : -1"
    >
        <td class="c-check">
            <AppCheckbox
                :data-test="`select-${row.id}`"
                :checked="selected"
                :disabled="!selectable"
                :aria-label="`Select ${row.name}`"
                @toggle="event => emit('select', event)"
            />
        </td>
        <td class="c-release">
            <div class="release">
                <CoverImage :release="row.id" size="row" />
                <span class="release-text">
                    <span class="release-name">
                        <TruncatedText
                            as="button"
                            class="link name"
                            :text="row.name"
                            :data-test="`name-${row.id}`"
                            @click="emit('name')"
                        />
                        <EncodingBadge v-if="row.notUtf8" :raw-name="row.rawName" />
                    </span>
                    <ReasonList
                        v-if="row.reason"
                        class="release-reason"
                        :reason="row.reason"
                        compact
                    />
                </span>
            </div>
        </td>
        <td class="c-state"><RowState :row="row" /></td>
    </tr>
</template>
