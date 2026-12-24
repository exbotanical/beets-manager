import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import CandidateText from '../../../src/components/release/CandidateText.vue'
import { candidate } from '../../support/views'

describe('CandidateText', () => {
    it('shows the similarity, summary, and source, with the ID as code that copies', () => {
        const wrapper = mount(CandidateText, { props: { candidate: candidate() } })
        expect([
            wrapper
                .text()
                .startsWith('95.0% Steve Reich - Drumming (1974), 4 tracks, MusicBrainz'),
            wrapper.get('code[data-test=release-id]').text(),
            wrapper.get('[data-test=copy]').attributes('aria-label'),
            wrapper.find('[data-test=use-candidate]').exists(),
        ]).toEqual([true, 'rel-drumming', 'Copy the MusicBrainz release ID', false])
    })

    it('offers a usable candidate, whose ID Use this release sends', async () => {
        const wrapper = mount(CandidateText, {
            props: { candidate: candidate(), usable: true },
        })
        await wrapper.get('[data-test=use-candidate]').trigger('click')
        expect(wrapper.emitted('use')).toEqual([['rel-drumming']])
    })
})
