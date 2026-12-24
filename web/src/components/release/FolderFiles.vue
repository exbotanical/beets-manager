<script setup lang="ts">
import { computed } from 'vue'

import TruncatedText from '../common/TruncatedText.vue'
import { byteSize } from '../queue/size'

import { fileGroups } from './files'

import type { FolderFileView } from '../../api/generated/types.gen'

// The files of a folder, by the disc folder that holds them, with each one's kind
// and size.
const props = defineProps<{ files: FolderFileView[]; totalBytes: number }>()

const KINDS: Readonly<Record<FolderFileView['kind'], string>> = {
    audio: 'Audio',
    image: 'Image',
    note: 'Note',
    other: 'Other',
}

const groups = computed(() => fileGroups(props.files))
const summary = computed(() => {
    const count = props.files.length
    return `${count === 1 ? '1 file' : `${String(count)} files`}, ${byteSize(props.totalBytes)}`
})
</script>

<template>
    <section class="folder-files" aria-labelledby="folder-files-title" data-test="files">
        <h3 id="folder-files-title" class="field-label">
            Files <span class="checks-summary">{{ summary }}</span>
        </h3>
        <p v-if="files.length === 0" class="field-source">The folder has no files.</p>
        <div v-for="group in groups" :key="group.folder" class="file-group">
            <p v-if="group.folder" class="file-folder mono">
                {{ group.folder }}/
                <span class="field-source">{{ byteSize(group.bytes) }}</span>
            </p>
            <table class="file-table">
                <thead class="sr-only">
                    <tr>
                        <th scope="col">Name</th>
                        <th scope="col">Kind</th>
                        <th scope="col">Size</th>
                    </tr>
                </thead>
                <tbody>
                    <tr
                        v-for="entry in group.files"
                        :key="entry.file.path"
                        :data-kind="entry.file.kind"
                    >
                        <td class="file-name mono">
                            <TruncatedText :text="entry.name" />
                        </td>
                        <td class="file-kind">{{ KINDS[entry.file.kind] }}</td>
                        <td class="file-size num">{{ byteSize(entry.file.size) }}</td>
                    </tr>
                </tbody>
            </table>
        </div>
    </section>
</template>
