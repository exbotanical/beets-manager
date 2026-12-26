<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import AppTooltip from '../common/AppTooltip.vue'
import FormattedText from '../common/FormattedText.vue'
import IconButton from '../common/IconButton.vue'
import { plainText } from '../common/parts'
import TruncatedText from '../common/TruncatedText.vue'

import { BUSY } from './busy'
import { SEVERITY_LABELS, STATUS_LABELS, statusDescription } from './checks'
import { detailParts, trackText } from './outcomes'
import OverrideControls from './OverrideControls.vue'

import type { IconName } from '../common/AppIcon.vue'
import type { CheckRow, CheckStatus } from './checks'

const props = withDefaults(
    defineProps<{ row: CheckRow; editable: boolean; busy?: boolean }>(),
    { busy: false },
)
const emit = defineEmits<{
    override: [enabled: boolean, justification: string]
    rerun: []
}>()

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
    return `${String(count)} ${count === 1 ? 'finding' : 'findings'} of ${props.row.component.label}`
})
// The tracks that an incomplete release lacks, which list below the check's line.
const missing = computed(() => {
    const { failure } = props.row.component
    return failure?.kind === 'incomplete'
        ? failure.missing.map(track => trackText(track))
        : []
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
            <AppTooltip focusable class="check-status" :text="statusDescription(row)">{{
                STATUS_LABELS[row.status]
            }}</AppTooltip>
            <span class="check-name"
                ><span class="check-label">{{ row.component.label }}</span
                ><code class="check-id">{{ row.component.name }}</code></span
            >
            <TruncatedText
                class="check-detail"
                data-test="check-detail"
                :text="plainText(row.detail)"
                :lines="2"
                ><FormattedText :parts="row.detail"
            /></TruncatedText>
            <span class="check-actions">
                <CollapsibleTrigger
                    v-if="findings.length > 0"
                    class="check-toggle"
                    :data-test="`findings-${row.component.name}`"
                    :aria-label="findingsLabel"
                    ><span class="num">{{ findings.length }}</span
                    ><span class="group-chevron"><AppIcon name="chevron" /></span
                ></CollapsibleTrigger>
                <IconButton
                    v-if="editable"
                    :test="`rerun-${row.component.name}`"
                    icon="rerun"
                    :label="`Re-run ${row.component.label}`"
                    :enabled="!busy"
                    :reason="BUSY"
                    quiet
                    @act="emit('rerun')"
                />
            </span>
        </div>
        <ul v-if="missing.length > 0" class="missing-tracks" data-test="missing-tracks">
            <li v-for="track in missing" :key="track">{{ track }}</li>
        </ul>
        <CollapsibleContent v-if="findings.length > 0">
            <ul class="findings">
                <li
                    v-for="(finding, index) in findings"
                    :key="index"
                    class="finding"
                    :data-severity="finding.severity"
                >
                    <code class="finding-path">{{ finding.path }}</code>
                    <span class="finding-severity count-tag">{{
                        SEVERITY_LABELS[finding.severity]
                    }}</span>
                    <TruncatedText
                        class="finding-detail"
                        :text="plainText(detailParts(finding.detail))"
                        :lines="2"
                        ><FormattedText :parts="detailParts(finding.detail)"
                    /></TruncatedText>
                </li>
            </ul>
        </CollapsibleContent>
        <OverrideControls
            v-if="overrides"
            :component="row.component"
            :busy="busy"
            @override="(enabled, text) => emit('override', enabled, text)"
        />
        <p v-if="justification" class="check-note">Justification: {{ justification }}</p>
    </CollapsibleRoot>
</template>
