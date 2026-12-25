<script setup lang="ts">
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import FormattedText from '../common/FormattedText.vue'

import { reasonLines } from './outcomes'

import type { ReasonView } from '../../api/generated/types.gen'
import type { IconName } from '../common/AppIcon.vue'
import type { ReasonLine } from './outcomes'

// A reason as a list: a line for each check that stops the release, with its icon,
// its label, and its facts, or the one line of any other reason. A `compact` list
// leaves out the icons, for a table row.
const props = withDefaults(defineProps<{ reason: ReasonView; compact?: boolean }>(), {
    compact: false,
})

const ICONS: Readonly<Record<NonNullable<ReasonLine['outcome']>, IconName>> = {
    fail: 'close',
    not_run: 'dash',
    blocked: 'dash',
}

const lines = computed(() => reasonLines(props.reason))
</script>

<template>
    <ul class="reason-list" :data-compact="compact || undefined" data-test="reason-list">
        <li
            v-for="(line, index) in lines"
            :key="index"
            class="reason-line"
            :data-outcome="line.outcome ?? undefined"
        >
            <AppIcon
                v-if="!compact"
                class="reason-icon"
                :name="line.outcome === null ? 'alert' : ICONS[line.outcome]"
            />
            <span class="reason-text"
                ><span v-if="line.label" class="reason-label">{{ line.label }}: </span
                ><FormattedText :parts="line.parts"
            /></span>
        </li>
    </ul>
</template>
