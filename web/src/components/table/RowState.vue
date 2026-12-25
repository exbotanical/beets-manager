<script setup lang="ts">
import { computed } from 'vue'

import AppTooltip from '../common/AppTooltip.vue'

import { stateDescription } from './descriptions'
import { rowStatus } from './rows'
import { rowTone } from './tone'

import type { TableRow } from './rows'

const props = defineProps<{ row: TableRow }>()

const status = computed(() => rowStatus(props.row))
const tone = computed(() => rowTone(props.row))
const description = computed(() => stateDescription(props.row))
</script>

<template>
    <span
        v-if="status.unknown"
        class="skeleton"
        role="status"
        aria-label="Loading the queue"
        :data-test="`state-${row.id}`"
    />
    <span v-else class="state">
        <AppTooltip
            focusable
            :text="description"
            :data-test="`state-${row.id}`"
            class="state-badge"
            :data-tone="tone"
            ><span class="lamp" aria-hidden="true" />{{ status.label }}</AppTooltip
        >
        <span
            v-if="status.place !== null"
            class="state-detail num"
            :data-test="`place-${row.id}`"
            :aria-label="`place ${status.place} in line`"
            >#{{ status.place }}</span
        >
        <span v-if="status.percent !== null" class="state-detail num"
            >{{ status.percent }}%</span
        >
        <progress
            v-if="status.percent !== null"
            class="meter"
            max="100"
            :value="status.percent"
            :aria-label="`${status.label}: ${status.percent}%`"
        />
        <progress
            v-else-if="status.indeterminate"
            class="meter"
            :aria-label="status.label"
        />
    </span>
</template>
