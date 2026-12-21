<script setup lang="ts">
import CoverImage from '../common/CoverImage.vue'
import EncodingBadge from '../common/EncodingBadge.vue'
import { pathText } from '../common/path'
import PathSegments from '../common/PathSegments.vue'
import TruncatedText from '../common/TruncatedText.vue'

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
            <input
                type="checkbox"
                :data-test="`select-${row.id}`"
                :checked="selected"
                :disabled="!selectable"
                :aria-label="`Select ${row.name}`"
                @click="event => emit('select', event)"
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
                    <TruncatedText
                        v-if="row.reason"
                        class="release-reason"
                        :text="row.reason"
                    />
                </span>
            </div>
        </td>
        <td class="c-state"><RowState :row="row" /></td>
        <td class="c-dest">
            <TruncatedText
                v-if="row.release"
                data-test="destination"
                :text="pathText(row.release.destination)"
                ><PathSegments :segments="row.release.destination"
            /></TruncatedText>
        </td>
        <td class="c-match">
            <template v-if="row.release">
                <span
                    v-if="row.release.section === 'planning'"
                    class="skeleton"
                    aria-busy="true"
                    data-test="skeleton"
                />
                <TruncatedText
                    v-else
                    class="match-text"
                    :text="row.release.match ?? ''"
                />
            </template>
        </td>
    </tr>
</template>
