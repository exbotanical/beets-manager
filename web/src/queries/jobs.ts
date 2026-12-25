import { useQuery, useQueryCache } from '@pinia/colada'

import { getJob } from '../api/generated/sdk.gen'

import type { JobDetail, JobSummary } from '../api/generated/types.gen'

type Revised = Pick<JobSummary, 'id' | 'revision'>

/** Returns the key of a job's detail at a revision, which no later change reuses. */
export function jobKey(job: Revised): string[] {
    return ['jobs', job.id, String(job.revision)]
}

async function fetchJob(id: string): Promise<JobDetail> {
    return (await getJob({ path: { job: id }, throwOnError: true })).data
}

/**
 * The detail of the job `job()` at the revision that the queue lists. A revision
 * that the cache has is not fetched again; until a new revision arrives, the last
 * one shows.
 */
export function useJobDetail(job: () => JobSummary) {
    return useQuery({
        key: () => jobKey(job()),
        query: async () => fetchJob(job().id),
        staleTime: Number.POSITIVE_INFINITY,
        placeholderData: previous => previous,
    })
}

/** The details of the jobs `jobs()`, in order, each from the cache when it has the revision. */
export function useJobDetails(jobs: () => readonly JobSummary[]) {
    const cache = useQueryCache()

    async function detail(job: JobSummary): Promise<JobDetail> {
        const cached = cache.getQueryData<JobDetail>(jobKey(job))
        if (cached !== undefined) {
            return cached
        }
        const fetched = await fetchJob(job.id)
        cache.setQueryData(jobKey(fetched), fetched)
        return fetched
    }

    // Until a new revision arrives, the last one shows, while the jobs are the same.
    function sameJobs(details: readonly JobDetail[] | undefined): boolean {
        const listed = jobs()
        return (
            details?.length === listed.length &&
            details.every((detail, index) => detail.id === listed[index]?.id)
        )
    }

    return useQuery({
        key: () => ['job-details', ...jobs().map(job => jobKey(job).join(':'))],
        query: async () => Promise.all(jobs().map(async job => detail(job))),
        staleTime: Number.POSITIVE_INFINITY,
        placeholderData: previous => (sameJobs(previous) ? previous : undefined),
    })
}
