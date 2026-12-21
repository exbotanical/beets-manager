<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'

import CheckItem from './CheckItem.vue'
import { checkGroups, STATUS_LABELS, statusCounts } from './checks'

import type { ComponentView } from '../../api/generated/types.gen'

const props = defineProps<{ components: ComponentView[]; editable: boolean }>()
const emit = defineEmits<{
    override: [check: string, enabled: boolean, justification: string]
}>()

const groups = computed(() => checkGroups(props.components))
const summary = computed(() =>
    statusCounts(groups.value)
        .map(
            ([status, count]) =>
                `${String(count)} ${STATUS_LABELS[status].toLowerCase()}`,
        )
        .join(' · '),
)
</script>

<template>
    <section v-if="components.length > 0" class="checks" aria-labelledby="checks-title">
        <h3 id="checks-title" class="field-label">
            Checks <span class="checks-summary">{{ summary }}</span>
        </h3>
        <ul class="check-list">
            <CheckItem
                v-for="row in groups.attention"
                :key="row.component.name"
                :row="row"
                :editable="editable"
                @override="
                    (enabled, text) => emit('override', row.component.name, enabled, text)
                "
            />
            <CollapsibleRoot
                v-if="groups.passed.length > 0"
                as="li"
                class="checks-passed"
            >
                <CollapsibleTrigger class="check-summary" data-test="passed-checks"
                    ><span class="group-chevron"><AppIcon name="chevron" /></span
                    ><AppIcon class="check-icon" name="check" /><span
                        >{{ groups.passed.length }} passed</span
                    ></CollapsibleTrigger
                >
                <CollapsibleContent>
                    <ul class="check-list">
                        <CheckItem
                            v-for="row in groups.passed"
                            :key="row.component.name"
                            :row="row"
                            :editable="editable"
                        />
                    </ul>
                </CollapsibleContent>
            </CollapsibleRoot>
        </ul>
    </section>
</template>
