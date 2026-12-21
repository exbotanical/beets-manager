<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import HintTooltip from '../common/HintTooltip.vue'
import TruncatedText from '../common/TruncatedText.vue'

import { SEVERITY_LABELS, STATUS_LABELS, statusDescription } from './checks'
import OverrideControls from './OverrideControls.vue'

import type { IconName } from '../common/AppIcon.vue'
import type { CheckRow, CheckStatus } from './checks'

const props = defineProps<{ row: CheckRow; editable: boolean }>()
const emit = defineEmits<{ override: [enabled: boolean, justification: string] }>()

const ICONS: Readonly<Record<CheckStatus, IconName>> = {
    fail: 'close',
    overridden: 'check',
    warn: 'alert',
    blocked: 'dash',
    not_run: 'dash',
    pass: 'check',
}

const findings = computed(() => props.row.component.findings)
const findingsLabel = computed(() => {
    const count = findings.value.length
    return `${String(count)} ${count === 1 ? 'finding' : 'findings'} of ${props.row.component.name}`
})
const overrides = computed(() => props.editable && props.row.component.control !== 'none')
const justification = computed(() =>
    props.editable || !props.row.component.overridden
        ? ''
        : props.row.component.justification,
)
</script>

<template>
    <CollapsibleRoot
        as="li"
        class="check"
        :data-status="row.status"
        :data-check="row.component.name"
    >
        <div class="check-line">
            <AppIcon class="check-icon" :name="ICONS[row.status]" />
            <HintTooltip class="check-status" :text="statusDescription(row)">{{
                STATUS_LABELS[row.status]
            }}</HintTooltip>
            <span class="check-name"
                ><span class="check-label">{{ row.component.label }}</span
                ><code class="check-id">{{ row.component.name }}</code></span
            >
            <TruncatedText class="check-detail" :text="row.detail" />
            <CollapsibleTrigger
                v-if="findings.length > 0"
                class="check-toggle"
                :data-test="`findings-${row.component.name}`"
                :aria-label="findingsLabel"
                ><span class="num">{{ findings.length }}</span
                ><span class="group-chevron"><AppIcon name="chevron" /></span
            ></CollapsibleTrigger>
        </div>
        <CollapsibleContent v-if="findings.length > 0">
            <ul class="findings">
                <li
                    v-for="(finding, index) in findings"
                    :key="index"
                    class="finding"
                    :data-severity="finding.severity"
                >
                    <span class="finding-severity">{{
                        SEVERITY_LABELS[finding.severity]
                    }}</span>
                    <code class="finding-path">{{ finding.path }}</code>
                    <span class="finding-detail">{{ finding.detail }}</span>
                </li>
            </ul>
        </CollapsibleContent>
        <OverrideControls
            v-if="overrides"
            :component="row.component"
            @override="(enabled, text) => emit('override', enabled, text)"
        />
        <p v-if="justification" class="check-note">Justification: {{ justification }}</p>
    </CollapsibleRoot>
</template>
