import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import CopyButton from '../../../src/components/common/CopyButton.vue'

describe('CopyButton', () => {
    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('copies its text and says so', async () => {
        const writeText = vi.fn(async () => {})
        vi.stubGlobal('isSecureContext', true)
        vi.stubGlobal('navigator', { clipboard: { writeText } })
        const wrapper = mount(CopyButton, {
            props: { text: 'rel-1', label: 'Copy the MusicBrainz release ID' },
        })
        const button = wrapper.get('[data-test=copy]')
        await button.trigger('click')
        await flushPromises()
        expect([
            writeText.mock.calls,
            button.attributes('aria-label'),
            wrapper.get('[role=status]').text(),
        ]).toEqual([[['rel-1']], 'Copy the MusicBrainz release ID', 'Copied'])
    })
})
