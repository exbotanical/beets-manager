import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ReleaseDiff from '../../../src/components/release/ReleaseDiff.vue'
import { preview } from '../../support/views'

import type { PreviewView, TagRowView } from '../../../src/api/generated/types.gen'

function diff(shown: PreviewView = preview(), sharedWith: string[] = []) {
    return mount(ReleaseDiff, {
        props: { preview: shown, replace: false, sharedWith },
        attachTo: document.body,
    })
}

/** Mounts the diff, with every file's changes opened by Expand all. */
async function opened(shown: PreviewView = preview()) {
    const wrapper = diff(shown)
    await wrapper.get('[data-test=toggle-files]').trigger('click')
    return wrapper
}

function tags(wrapper: ReturnType<typeof diff>): string[] {
    return wrapper.findAll('[data-test=tag-row] th').map(cell => cell.text())
}

function twoFiles(): PreviewView {
    const [file] = preview().files
    if (!file) {
        throw new Error('a file was expected')
    }
    return preview({ files: [file, { ...file, source: '02.flac' }] })
}

describe('ReleaseDiff', () => {
    it('starts with each file collapsed, and Expand all opens every file', async () => {
        const wrapper = diff(twoFiles())
        const toggle = wrapper.get('[data-test=toggle-files]')
        const before = [toggle.attributes('aria-label'), tags(wrapper).length]
        await toggle.trigger('click')
        expect([before, [toggle.attributes('aria-label'), tags(wrapper)]]).toEqual([
            ['Expand all', 0],
            ['Collapse all', ['genres', 'title', 'genres', 'title']],
        ])
        wrapper.unmount()
    })

    it('Collapse all closes every file once each is open', async () => {
        const wrapper = await opened(twoFiles())
        await wrapper.get('[data-test=toggle-files]').trigger('click')
        expect([
            wrapper.get('[data-test=toggle-files]').attributes('aria-label'),
            tags(wrapper),
        ]).toEqual(['Expand all', []])
        wrapper.unmount()
    })

    it('reads Collapse all once the user opens the last closed file by hand', async () => {
        const wrapper = diff(twoFiles())
        for (const summary of wrapper.findAll('.file-summary')) {
            await summary.trigger('click')
        }
        expect([
            wrapper.get('[data-test=toggle-files]').attributes('aria-label'),
            tags(wrapper).length,
        ]).toEqual(['Collapse all', 4])
        wrapper.unmount()
    })

    it('shows the normalized tags first and the raw tags behind the toggle', async () => {
        const wrapper = await opened()
        const normalized = tags(wrapper)
        await wrapper.get('[data-test=tag-view-raw]').trigger('click')
        expect([normalized, tags(wrapper)]).toEqual([
            ['genres', 'title'],
            ['GENRE', 'TITLE'],
        ])
        wrapper.unmount()
    })

    it('marks each row with its change and the changed characters', async () => {
        const wrapper = await opened()
        const changed = wrapper.get('[data-test=tag-row][data-change=changed]')
        expect([
            wrapper.findAll('[data-test=tag-row][data-change=added]').length,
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

    it('shows markup in a tag value as text', async () => {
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
        const wrapper = await opened(preview({ files: [{ ...file, tags: [row] }] }))
        expect([tags(wrapper), wrapper.find('img').exists()]).toEqual([['title'], false])
        wrapper.unmount()
    })

    it('notes the other releases whose album folder is this one', () => {
        const wrapper = diff(preview(), ['Live'])
        expect(wrapper.get('[data-test=segments-note]').text()).toContain('Live')
        wrapper.unmount()
    })

    it('lets a tag key wrap only after an underscore', async () => {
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
        const wrapper = await opened(preview({ files: [{ ...file, tags: [row] }] }))
        const key = wrapper.get('[data-test=tag-row] th')
        expect([key.text(), key.element.innerHTML.replaceAll(/<!--.*?-->/g, '')]).toEqual(
            ['mb_releasegroupid', 'mb_<wbr>releasegroupid<wbr>'],
        )
        wrapper.unmount()
    })

    it('shows each other file that moves as its old path removed and its new path added', () => {
        const changes = diff()
            .findAll('[data-test=path-change]')
            .map(change =>
                change
                    .findAll('code')
                    .map(code => [code.attributes('data-change'), code.text()]),
            )
        expect(changes).toEqual([
            [
                ['removed', '− cover.png'],
                ['added', '+ cover.jpg'],
            ],
            [
                ['removed', '− back.png'],
                ['added', '+ Steve Reich/Drumming/back.png'],
            ],
        ])
    })

    it('shows each other file that the import deletes as its path removed', () => {
        const deleted = diff().get('[data-test=diff-images] li[data-change=removed] code')
        expect([deleted.attributes('data-change'), deleted.text()]).toEqual([
            'removed',
            '− notes.txt',
        ])
    })
})
