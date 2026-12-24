<script setup lang="ts">
import {
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogOverlay,
    AlertDialogPortal,
    AlertDialogRoot,
    AlertDialogTitle,
    AlertDialogTrigger,
} from 'reka-ui'
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { postCancel, postStop } from '../../api/generated/sdk.gen'

import RunProgress from './RunProgress.vue'
import { failedSentence, importedSentence, skippedSentence } from './summary'

import type { ProgressView } from '../../api/events'
import type { Phase, RunView } from '../../api/generated/types.gen'

const props = defineProps<{ view: RunView; progress: null | ProgressView }>()

const ACTIVE: ReadonlySet<Phase> = new Set(['planning', 'reviewing', 'applying'])

const active = computed(() => ACTIVE.has(props.view.phase))
const reviewing = computed(() => props.view.phase === 'reviewing')

const stopped = ref(false)
watch(
    () => props.view.id,
    () => {
        stopped.value = false
    },
)

async function stop(): Promise<void> {
    stopped.value = true
    await postStop({ body: {}, throwOnError: true })
}

async function cancel(): Promise<void> {
    await postCancel({ body: {}, throwOnError: true })
}
</script>

<template>
    <div class="run" data-test="run-controls">
        <template v-if="active">
            <template v-if="reviewing">
                <p v-if="view.error" class="error">{{ view.error }}</p>
            </template>
            <template v-else>
                <p class="runstat">
                    <span class="lamp" aria-hidden="true" />{{ view.phase }}
                </p>
                <RunProgress :progress="progress" />
            </template>
            <div class="run-actions">
                <RouterLink v-if="reviewing" class="btn btn-primary" to="/run/review"
                    >Review</RouterLink
                >
                <button v-else type="button" class="btn btn-primary" disabled>
                    Review
                </button>
                <AlertDialogRoot>
                    <AlertDialogTrigger class="btn btn-quiet" :disabled="!reviewing"
                        >Cancel</AlertDialogTrigger
                    >
                    <AlertDialogPortal>
                        <AlertDialogOverlay class="dialog-overlay" />
                        <AlertDialogContent class="dialog">
                            <AlertDialogTitle class="dialog-title"
                                >Cancel the run?</AlertDialogTitle
                            >
                            <AlertDialogDescription class="dialog-text">
                                Nothing is imported, and every choice of this run is
                                discarded.
                            </AlertDialogDescription>
                            <div class="dialog-actions">
                                <AlertDialogCancel class="btn"
                                    >Keep reviewing</AlertDialogCancel
                                >
                                <AlertDialogAction class="btn btn-primary" @click="cancel"
                                    >Cancel the run</AlertDialogAction
                                >
                            </div>
                        </AlertDialogContent>
                    </AlertDialogPortal>
                </AlertDialogRoot>
                <button
                    type="button"
                    class="btn"
                    data-test="stop"
                    :disabled="reviewing"
                    @click="stop"
                >
                    {{ stopped ? 'Abort' : 'Stop' }}
                </button>
            </div>
        </template>
        <template v-else>
            <p class="runstat">The run is {{ view.phase }}.</p>
            <template v-if="view.summary">
                <p>{{ importedSentence(view.summary) }}</p>
                <ul class="plain-list">
                    <li v-for="line in view.summary.refused" :key="line">
                        {{ skippedSentence(line) }}
                    </li>
                    <li v-for="line in view.summary.failed" :key="line" class="error">
                        {{ failedSentence(line) }}
                    </li>
                </ul>
            </template>
            <p v-if="view.error" class="error">{{ view.error }}</p>
        </template>
    </div>
</template>
