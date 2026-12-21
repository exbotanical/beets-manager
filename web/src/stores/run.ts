import { useQuery } from '@pinia/colada'
import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

import { subscribeRun } from '../api/events'
import { getRun } from '../api/generated/sdk.gen'

import type { EventStream, LogLines, ProgressView } from '../api/events'

/**
 * The current run: its view, which each new version and its end refetch, and its
 * progress and log. The store follows the run's events from the first fetch that
 * names the run until the run ends, whichever view is mounted.
 */
export const useRunStore = defineStore('run', () => {
    const version = ref(-1)
    const progress = ref<null | ProgressView>(null)
    const log = ref<string[]>([])
    const run = useQuery({
        key: ['run'],
        query: async () => (await getRun({ throwOnError: true })).data,
    })
    let unsubscribe: (() => void) | null = null

    function onVersion(next: number): void {
        if (next > version.value) {
            version.value = next
            void run.refetch()
        }
    }

    function onProgress(next: ProgressView): void {
        progress.value = next
    }

    function onLog(next: LogLines): void {
        log.value = [...log.value.slice(0, next.start), ...next.lines]
    }

    function onEnd(): void {
        void run.refetch()
    }

    /** Subscribes to the current run's events, counting its versions from the start. */
    function connect(open?: () => EventStream): void {
        disconnect()
        version.value = -1
        progress.value = null
        log.value = []
        unsubscribe = subscribeRun({ onVersion, onProgress, onLog, onEnd }, open)
    }

    async function refetch(): Promise<void> {
        await run.refetch()
    }

    function disconnect(): void {
        unsubscribe?.()
        unsubscribe = null
    }

    watch(
        () => run.data.value?.id,
        id => {
            if (id !== undefined) {
                connect()
            }
        },
        { immediate: true },
    )

    return {
        view: run.data,
        error: run.error,
        version,
        progress,
        log,
        connect,
        onVersion,
        refetch,
    }
})
