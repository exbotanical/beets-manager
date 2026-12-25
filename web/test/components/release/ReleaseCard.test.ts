import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it } from 'vitest'

import { client } from '../../../src/api/generated/client.gen'
import ReleaseCard from '../../../src/components/release/ReleaseCard.vue'
import {
    candidate,
    folderDetail,
    jobView,
    pending,
    queueView,
    readyRelease,
    resolved,
} from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { ReleaseView } from '../../../src/api/generated/types.gen'

const PLANNING = readyRelease('a', {
    section: 'planning',
    destination: [
        pending('$albumartist', 'albumartist'),
        pending('$album%aunique{}', 'album'),
    ],
})

const JSON_HEADERS = { 'content-type': 'application/json' }

const FAILED = readyRelease('a', {
    section: 'failed',
    reason: {
        kind: 'not_accepted',
        stoppers: [
            {
                name: 'match',
                label: 'Metadata match',
                outcome: 'fail',
                failure: { kind: 'below_threshold', similarity: 0.6, threshold: 0.75 },
                blocked_by: null,
            },
            {
                name: 'completeness',
                label: 'Track completeness',
                outcome: 'blocked',
                failure: null,
                blocked_by: 'match',
            },
        ],
    },
    choice: null,
    preview: null,
    others: [candidate({ release_id: 'rel-other', similarity: 0.6 })],
})

/** Answers the folder detail of the release, which lists one audio file. */
function serving(): void {
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            const id = new URL(request.url).pathname.split('/').at(-1) ?? ''
            return new Response(JSON.stringify(folderDetail(id)), {
                headers: JSON_HEADERS,
            })
        },
    })
}

// A job outside its review, such as one that imports, cannot be edited.
function card(release: ReleaseView, editable: boolean) {
    serving()
    const state: JobState = editable ? 'ready' : 'importing'
    const job = jobView(release, { state })
    return mount(ReleaseCard, {
        props: { job, queue: queueView({ jobs: [job] }) },
        attachTo: document.body,
        global: { plugins: [createPinia(), PiniaColada] },
    })
}

/** Mounts an editable card of `release` and records each POST's path and body. */
function posting(release: ReleaseView): {
    wrapper: ReturnType<typeof card>
    posted: unknown[]
} {
    const posted: unknown[] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            const path = new URL(request.url).pathname
            if (request.method === 'POST') {
                posted.push([path, await request.json()])
                return new Response(null, { status: 204 })
            }
            return new Response(
                JSON.stringify(folderDetail(path.split('/').at(-1) ?? '')),
                {
                    headers: JSON_HEADERS,
                },
            )
        },
    })
    const job = jobView(release, {
        state: release.section === 'failed' ? 'failed' : 'ready',
    })
    const wrapper = mount(ReleaseCard, {
        props: { job, queue: queueView({ jobs: [job] }) },
        attachTo: document.body,
        global: { plugins: [createPinia(), PiniaColada] },
    })
    return { wrapper, posted }
}

describe('ReleaseCard', () => {
    it('offers a failed release its candidates and a release ID of its own', async () => {
        const { wrapper, posted } = posting(FAILED)
        const identify = wrapper.find('form.identify')
        await wrapper.get('[data-test=others] [data-test=use-candidate]').trigger('click')
        await flushPromises()
        expect([
            wrapper.get('[data-test=match] dt').text(),
            identify.exists(),
            posted,
        ]).toEqual([
            'Best candidate',
            true,
            [['/api/jobs/job-a/identify', { answer: 'rel-other' }]],
        ])
    })

    it.each([
        ['a best candidate below the threshold', FAILED],
        ['the match of a ready release', readyRelease('a')],
    ])(
        'offers to use %s, which identifies the release with it',
        async (_name, release) => {
            const { wrapper, posted } = posting(release)
            await wrapper
                .get('[data-test=match] [data-test=use-candidate]')
                .trigger('click')
            await flushPromises()
            expect(posted).toEqual([
                ['/api/jobs/job-a/identify', { answer: 'rel-drumming' }],
            ])
        },
    )

    it('offers no candidate to a job outside its review', () => {
        const wrapper = card(FAILED, false)
        expect(wrapper.find('[data-test=use-candidate]').exists()).toBe(false)
    })

    it('lists each check that stops a failed release, with its facts', () => {
        const { wrapper } = posting(FAILED)
        expect(
            wrapper.findAll('[data-test=reason] .reason-line').map(line => line.text()),
        ).toEqual([
            'Metadata match: Best match 60.0%, below the 75% threshold',
            'Track completeness: Blocked by Metadata match',
        ])
        wrapper.unmount()
    })

    it('shows why a job that a duplicate in the library blocks was skipped', () => {
        serving()
        const job = jobView(readyRelease(), {
            state: 'skipped',
            reason: {
                kind: 'duplicate_in_library',
                albums: [
                    {
                        album_id: 2433,
                        artist: 'LTJ Bukem & Peshay',
                        album: '19.5',
                        year: 1994,
                    },
                ],
            },
        })
        const wrapper = mount(ReleaseCard, {
            props: { job, queue: queueView({ jobs: [job] }) },
            global: { plugins: [createPinia(), PiniaColada] },
        })
        const banner = wrapper.get('[data-test=job-reason]')
        expect([banner.text(), banner.attributes('data-tone')]).toEqual([
            'beets skipped it as a duplicate: the library has LTJ Bukem & Peshay - 19.5 (1994), album 2433',
            'danger',
        ])
        wrapper.unmount()
    })

    it('names the album that a ready release replaces, and its folder in code', () => {
        const wrapper = card(readyRelease(), false)
        const replaced = wrapper.get('[data-test=choice] .fact-wide:last-child dd')
        expect([replaced.text(), replaced.get('code').text()]).toEqual([
            'Steve Reich - Drumming (1971, FLAC) in /music/Steve Reich/Drumming',
            '/music/Steve Reich/Drumming',
        ])
        wrapper.unmount()
    })

    it('keeps the release ID form of a ready release behind Match another release', async () => {
        const { wrapper } = posting(readyRelease())
        const before = wrapper.find('form.identify').exists()
        await wrapper.get('[data-test=match-another]').trigger('click')
        expect([before, wrapper.find('form.identify').exists()]).toEqual([false, true])
    })

    it('lists the files of its folder', async () => {
        const wrapper = card(readyRelease(), false)
        await flushPromises()
        expect(wrapper.get('[data-test=files]').text()).toContain('01.flac')
        wrapper.unmount()
    })

    it('renders no input on a card that cannot be edited', () => {
        const wrapper = card(readyRelease(), false)
        expect([
            wrapper.find('input').exists(),
            wrapper.get('[data-test=choice]').text(),
        ]).toEqual([false, expect.stringContaining('Jazz')])
        wrapper.unmount()
    })

    it('shows a planning card with its match skeleton and pending segments', () => {
        const wrapper = card(PLANNING, false)
        expect([
            wrapper.find('[data-test=skeleton]').exists(),
            wrapper.findAll('[data-test=segment-pending]').map(segment => segment.text()),
        ]).toEqual([true, ['$albumartist', '$album%aunique{}']])
        wrapper.unmount()
    })

    it('reveals every change on Show all changes', async () => {
        const wrapper = card(readyRelease(), true)
        const hidden = wrapper.find('[data-test=diff-files]').exists()
        await wrapper.get('[data-test=show-changes]').trigger('click')
        expect([hidden, wrapper.find('[data-test=diff-files]').exists()]).toEqual([
            false,
            true,
        ])
        wrapper.unmount()
    })

    it('shows the destination of each new view', async () => {
        const wrapper = card(readyRelease(), true)
        const release = readyRelease('a', {
            destination: [resolved('Jazz'), resolved('Drumming')],
        })
        await wrapper.setProps({ job: jobView(release) })
        expect(wrapper.get('[data-test=destination]').text()).toBe('Jazz/Drumming')
        wrapper.unmount()
    })

    it('asks the page to close the detail', async () => {
        const wrapper = card(readyRelease(), true)
        await wrapper.get('[data-test=close]').trigger('click')
        expect(wrapper.emitted('close')).toEqual([[]])
        wrapper.unmount()
    })

    it('offers no Import this release checkbox, and offers Replace', () => {
        const wrapper = card(readyRelease(), true)
        expect([
            wrapper.find('[data-test=include]').exists(),
            wrapper.find('[data-test=replace]').exists(),
            wrapper.text().includes('Import this release'),
        ]).toEqual([false, true, false])
        wrapper.unmount()
    })

    it('marks a planning card busy with placeholders', () => {
        const wrapper = card(PLANNING, false)
        expect([
            wrapper.get('article').attributes('aria-busy'),
            wrapper.findAll('.skeleton').length > 0,
        ]).toEqual(['true', true])
        wrapper.unmount()
    })
})
