<script setup lang="ts">
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import AppTooltip from '../common/AppTooltip.vue'
import FormattedText from '../common/FormattedText.vue'
import TruncatedText from '../common/TruncatedText.vue'

import { reasonLines, reasonLineText } from './outcomes'

import type { ReasonView } from '../../api/generated/types.gen'
import type { IconName } from '../common/AppIcon.vue'
import type { ReasonLine } from './outcomes'

// A reason as a list: a line for each check that stops the release, with its icon,
// its label, and its facts, or the one line of any other reason. Each line shows on
// at most two lines, and a cut line shows in full in a tooltip. A `compact` list, for
// a table row, leaves out the icons, shows its first two lines on one line each, and
// counts the others, which show with them in a tooltip.
const props = withDefaults(defineProps<{ reason: ReasonView; compact?: boolean }>(), {
    compact: false,
})

const COMPACT_LINES = 2
const ICONS: Readonly<Record<NonNullable<ReasonLine['outcome']>, IconName>> = {
    fail: 'close',
    not_run: 'dash',
    blocked: 'dash',
}

const lines = computed(() => reasonLines(props.reason))
const shown = computed(() =>
    props.compact ? lines.value.slice(0, COMPACT_LINES) : lines.value,
)
const hidden = computed(() => lines.value.length - shown.value.length)
const allText = computed(() => lines.value.map(reasonLineText).join('; '))
</script>

<template>
    <ul class="reason-list" :data-compact="compact || undefined" data-test="reason-list">
        <li
            v-for="(line, index) in shown"
            :key="index"
            class="reason-line"
            :data-outcome="line.outcome ?? undefined"
        >
            <AppIcon
                v-if="!compact"
                class="reason-icon"
                :name="line.outcome === null ? 'alert' : ICONS[line.outcome]"
            />
            <TruncatedText
                class="reason-text"
                :text="reasonLineText(line)"
                :lines="compact ? 1 : 2"
                ><span v-if="line.label" class="reason-label">{{ line.label }}: </span
                ><FormattedText :parts="line.parts"
            /></TruncatedText>
            <AppTooltip
                v-if="hidden > 0 && index === shown.length - 1"
                focusable
                class="reason-more count-tag"
                data-test="reason-more"
                :text="allText"
                >+{{ hidden }} more</AppTooltip
            >
        </li>
    </ul>
</template>
