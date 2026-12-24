import { useQuery } from '@pinia/colada'
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { subscribeQueue } from '../api/events'
import { getQueue } from '../api/generated/sdk.gen'

import type { EventStream, JobProgress, LogLines, QueueProgress } from '../api/events'

/**
 * The import queue: its view, which each new version refetches, and each job's
 * progress and the log, which its events carry. The store follows the events from
 * its first use, whichever view is mounted.
 */
export const useQueueStore = defineStore('queue', () => {
    const version = ref(-1)
    const progress = ref<ReadonlyMap<string, JobProgress>>(new Map())
    const log = ref<string[]>([])
    const queue = useQuery({
        key: ['queue'],
        query: async () => (await getQueue({ throwOnError: true })).data,
    })
    let unsubscribe: (() => void) | null = null

    function onVersion(next: number): void {
        if (next !== version.value) {
            version.value = next
            void queue.refetch()
        }
    }

    function onProgress(next: QueueProgress): void {
        progress.value = new Map(next.jobs.map(job => [job.id, job]))
    }

    function onLog(next: LogLines): void {
        log.value = [...log.value.slice(0, next.start), ...next.lines]
    }

    /** Subscribes to the queue's events, counting its versions afresh. */
    function connect(open?: () => EventStream): void {
        disconnect()
        version.value = -1
        unsubscribe = subscribeQueue({ onVersion, onProgress, onLog }, open)
    }

    async function refetch(): Promise<void> {
        await queue.refetch()
    }

    function disconnect(): void {
        unsubscribe?.()
        unsubscribe = null
    }

    connect()

    return {
        view: computed(() => queue.data.value ?? null),
        error: queue.error,
        version,
        progress,
        log,
        connect,
        disconnect,
        onVersion,
        refetch,
    }
})
