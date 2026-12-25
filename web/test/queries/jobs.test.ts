import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it } from 'vitest'
import { defineComponent, h } from 'vue'

import { useJobDetail, useJobDetails } from '../../src/queries/jobs'
import { serveApi } from '../support/api'
import { jobDetail, jobSummary, readyRelease } from '../support/views'

import type { JobSummary } from '../../src/api/generated/types.gen'

/** Serves each job's detail at the revision that `revisions` sets; returns the paths fetched. */
function serving(revisions: Map<string, number>): string[] {
    const fetched: string[] = []
    serveApi(path => {
        fetched.push(path)
        const id = path.split('/').at(-1) ?? ''
        const release = readyRelease(id.replace('job-', ''))
        return jobDetail(release, { revision: revisions.get(id) ?? 1 })
    })
    return fetched
}

function summary(id: string, revision: number): JobSummary {
    return jobSummary(readyRelease(id), { revision })
}

const Detail = defineComponent(
    (props: { job: JobSummary }) => {
        const detail = useJobDetail(() => props.job)
        return () => h('p', String(detail.data.value?.revision ?? 'none'))
    },
    { props: ['job'] },
)

const Details = defineComponent(
    (props: { jobs: JobSummary[] }) => {
        const details = useJobDetails(() => props.jobs)
        return () =>
            h(
                'p',
                (details.data.value ?? [])
                    .map(detail => `${detail.id}@${String(detail.revision)}`)
                    .join(' '),
            )
    },
    { props: ['jobs'] },
)

describe('useJobDetail', () => {
    it('fetches a job once per revision, and shows the last one until the next arrives', async () => {
        const revisions = new Map([['job-a', 1]])
        const fetched = serving(revisions)
        const wrapper = mount(Detail, {
            props: { job: summary('a', 1) },
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.setProps({ job: summary('a', 1) })
        await flushPromises()
        const unchanged = [fetched.length, wrapper.text()]
        revisions.set('job-a', 2)
        await wrapper.setProps({ job: summary('a', 2) })
        const loading = wrapper.text()
        await flushPromises()
        expect([unchanged, loading, fetched.length, wrapper.text()]).toEqual([
            [1, '1'],
            '1',
            2,
            '2',
        ])
        wrapper.unmount()
    })
})

describe('useJobDetails', () => {
    it('fetches only the jobs whose revision the cache does not have', async () => {
        const revisions = new Map([
            ['job-a', 1],
            ['job-b', 1],
        ])
        const fetched = serving(revisions)
        const wrapper = mount(Details, {
            props: { jobs: [summary('a', 1), summary('b', 1)] },
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        revisions.set('job-b', 2)
        await wrapper.setProps({ jobs: [summary('a', 1), summary('b', 2)] })
        await flushPromises()
        expect([fetched, wrapper.text()]).toEqual([
            ['/api/jobs/job-a', '/api/jobs/job-b', '/api/jobs/job-b'],
            'job-a@1 job-b@2',
        ])
        wrapper.unmount()
    })

    it('shows no detail of other jobs while the details of new ones load', async () => {
        serving(new Map())
        const wrapper = mount(Details, {
            props: { jobs: [summary('a', 1)] },
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.setProps({ jobs: [summary('b', 1)] })
        const loading = wrapper.text()
        await flushPromises()
        expect([loading, wrapper.text()]).toEqual(['', 'job-b@1'])
        wrapper.unmount()
    })
})
