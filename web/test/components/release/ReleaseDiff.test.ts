import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ReleaseDiff from '../../../src/components/release/ReleaseDiff.vue'
import { preview } from '../../support/views'

import type { PreviewView, TagRowView } from '../../../src/api/generated/types.gen'

function diff(shown: PreviewView = preview()) {
    return mount(ReleaseDiff, {
        props: { preview: shown, replace: false },
        attachTo: document.body,
    })
}

function tags(wrapper: ReturnType<typeof diff>): string[] {
    return wrapper.findAll('[data-test=tag-row] th').map(cell => cell.text())
}

describe('ReleaseDiff', () => {
    it('shows the normalized tags first and the raw tags behind the toggle', async () => {
        const wrapper = diff()
        const normalized = tags(wrapper)
        await wrapper.get('[data-test=tag-view-raw]').trigger('click')
        expect([normalized, tags(wrapper)]).toEqual([
            ['genres', 'title'],
            ['GENRE', 'TITLE'],
        ])
        wrapper.unmount()
    })

    it('marks each row with its change and the changed characters', () => {
        const wrapper = diff()
        const changed = wrapper.get('[data-test=tag-row][data-change=changed]')
        expect([
            wrapper.findAll('[data-change=added]').length,
            changed.get('del').text(),
            changed.get('ins').text(),
        ]).toEqual([1, '1', 'I'])
        wrapper.unmount()
    })

    it('heads the file tags and the library fields as separate sections', () => {
        const wrapper = diff()
        expect([
            wrapper.get('[data-test=diff-files] h3').text(),
            wrapper.get('[data-test=diff-fields] h3').text(),
        ]).toEqual([
            'File tags (written to the files)',
            'Library fields (beets only, not written to files)',
        ])
        wrapper.unmount()
    })

    it('shows markup in a tag value as text', () => {
        const [file] = preview().files
        if (!file) {
            throw new Error('a file was expected')
        }
        const row: TagRowView = {
            tag: 'title',
            before: [],
            after: ['<img src=x>'],
            change: 'added',
        }
        const wrapper = diff(preview({ files: [{ ...file, tags: [row] }] }))
        expect(wrapper.find('img').exists()).toBe(false)
        wrapper.unmount()
    })

    it('notes the other releases whose album folder is this one', () => {
        const wrapper = diff(preview({ shared_with: ['Live'] }))
        expect(wrapper.get('[data-test=segments-note]').text()).toContain('Live')
        wrapper.unmount()
    })

    it('lets a tag key wrap only after an underscore', () => {
        const [file] = preview().files
        if (!file) {
            throw new Error('a file was expected')
        }
        const row: TagRowView = {
            tag: 'mb_releasegroupid',
            before: [],
            after: ['x'],
            change: 'added',
        }
        const wrapper = diff(preview({ files: [{ ...file, tags: [row] }] }))
        const key = wrapper.get('[data-test=tag-row] th')
        expect([key.text(), key.element.innerHTML.replaceAll(/<!--.*?-->/g, '')]).toEqual(
            ['mb_releasegroupid', 'mb_<wbr>releasegroupid<wbr>'],
        )
        wrapper.unmount()
    })
})
