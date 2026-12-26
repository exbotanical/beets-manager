<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'

import { BUSY } from './busy'
import CheckItem from './CheckItem.vue'
import { checkGroups, STATUS_LABELS, statusCounts } from './checks'

import type { ComponentView } from '../../api/generated/types.gen'

// While the release is `editable`, each check can run again and each failure that an
// override accepts takes one; `busy` disables them while a change is sent.
const props = withDefaults(
    defineProps<{ components: ComponentView[]; editable: boolean; busy?: boolean }>(),
    { busy: false },
)
// `rerun` names the checks to run again; none names every check.
const emit = defineEmits<{
    override: [check: string, enabled: boolean, justification: string]
    rerun: [checks: string[]]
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
        <div class="checks-head">
            <h3 id="checks-title" class="field-label">
                Checks <span class="checks-summary">{{ summary }}</span>
            </h3>
            <button
                v-if="editable"
                type="button"
                class="btn"
                data-test="rerun-all"
                :disabled="busy"
                :title="busy ? BUSY : undefined"
                @click="emit('rerun', [])"
            >
                <AppIcon name="rerun" />Re-run all checks
            </button>
        </div>
        <ul class="check-list">
            <CheckItem
                v-for="row in groups.attention"
                :key="row.component.name"
                :row="row"
                :editable="editable"
                :busy="busy"
                @override="
                    (enabled, text) => emit('override', row.component.name, enabled, text)
                "
                @rerun="emit('rerun', [row.component.name])"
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
                            :busy="busy"
                            @rerun="emit('rerun', [row.component.name])"
                        />
                    </ul>
                </CollapsibleContent>
            </CollapsibleRoot>
        </ul>
    </section>
</template>
