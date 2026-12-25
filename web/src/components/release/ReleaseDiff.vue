<script setup lang="ts">
import {
    CollapsibleContent,
    CollapsibleRoot,
    CollapsibleTrigger,
    ToggleGroupItem,
    ToggleGroupRoot,
} from 'reka-ui'
import { computed, ref } from 'vue'

import { charSegments } from '../../lib/diff/segments'
import AppIcon from '../common/AppIcon.vue'
import AppTooltip from '../common/AppTooltip.vue'
import PathSegments from '../common/PathSegments.vue'

import { replacedName } from './outcomes'

import type {
    FilePreviewView,
    PreviewView,
    TagRowView,
} from '../../api/generated/types.gen'
import type { Segment } from '../../lib/diff/segments'

// `sharedWith` names the other ready releases of the queue whose album folder this is.
const props = defineProps<{
    preview: PreviewView
    replace: boolean
    sharedWith: string[]
}>()

type TagView = 'normalized' | 'raw'

const tagView = ref<TagView>('normalized')
// The files whose changes are open; each starts collapsed.
const openFiles = ref<ReadonlySet<string>>(new Set())

const allOpen = computed(
    () =>
        props.preview.files.length > 0 &&
        props.preview.files.every(file => openFiles.value.has(file.source)),
)

// The other files that the import renames in place or moves, each with its verb.
const pathChanges = computed(() => [
    ...props.preview.images.renamed.map(change => ({ ...change, verb: 'Renamed' })),
    ...props.preview.images.moved.map(change => ({ ...change, verb: 'Moved' })),
])
const sharedNote = computed(() => {
    const others = props.sharedWith
    return others.length > 0
        ? `also the folder of ${others.join(', ')}; the import settles the names`
        : null
})

function chooseView(value: unknown): void {
    if (value === 'normalized' || value === 'raw') {
        tagView.value = value
    }
}

function setOpen(source: string, open: boolean): void {
    const next = new Set(openFiles.value)
    if (open) {
        next.add(source)
    } else {
        next.delete(source)
    }
    openFiles.value = next
}

/** Opens every file's changes, or closes them all once every one is open. */
function toggleAll(): void {
    openFiles.value = allOpen.value
        ? new Set()
        : new Set(props.preview.files.map(file => file.source))
}

function rowsOf(file: FilePreviewView): TagRowView[] {
    return tagView.value === 'normalized' ? file.tags : file.raw_tags
}

/** Returns a tag key in parts that each end after an underscore, where the key may wrap. */
function keyParts(tag: string): string[] {
    return tag.split(/(?<=_)/)
}

/** Returns a changed row's character differences when each side has one value. */
function characters(row: TagRowView): null | Segment[] {
    const [before] = row.before
    const [after] = row.after
    return row.change !== 'changed' ||
        row.before.length !== 1 ||
        row.after.length !== 1 ||
        before === undefined ||
        after === undefined
        ? null
        : charSegments(before, after)
}
</script>

<template>
    <div class="changes-body">
        <ToggleGroupRoot
            type="single"
            class="segmented"
            data-test="tag-view"
            :model-value="tagView"
            aria-label="Tag names"
            @update:model-value="chooseView"
        >
            <ToggleGroupItem value="normalized" data-test="tag-view-normalized"
                >Normalized</ToggleGroupItem
            >
            <ToggleGroupItem value="raw" data-test="tag-view-raw">Raw</ToggleGroupItem>
        </ToggleGroupRoot>
        <section class="change-section" data-test="diff-files">
            <h3 class="change-title">
                File tags <span class="scope-note">(written to the files)</span>
            </h3>
            <p class="change-note">
                Normalized rows use beets' field names, the names that path formats and
                queries use; Raw rows show each format's own tags.
            </p>
            <div class="detail-actions">
                <AppTooltip :text="allOpen ? 'Collapse all' : 'Expand all'">
                    <button
                        type="button"
                        class="btn btn-quiet btn-icon"
                        data-test="toggle-files"
                        :aria-label="allOpen ? 'Collapse all' : 'Expand all'"
                        :aria-expanded="allOpen"
                        @click="toggleAll"
                    >
                        <AppIcon :name="allOpen ? 'collapse' : 'expand'" />
                    </button>
                </AppTooltip>
            </div>
            <ol class="file-list">
                <CollapsibleRoot
                    v-for="file in preview.files"
                    :key="file.source"
                    as="li"
                    class="file"
                    :open="openFiles.has(file.source)"
                    :data-test="`diff-file-${file.source}`"
                    @update:open="open => setOpen(file.source, open)"
                >
                    <CollapsibleTrigger class="file-summary">
                        <span class="group-chevron"><AppIcon name="chevron" /></span>
                        <span class="file-paths">
                            <code class="path-from">{{ file.source }}</code>
                            <AppIcon name="arrow" />
                            <PathSegments
                                :segments="file.destination"
                                :note="sharedNote"
                            />
                        </span>
                    </CollapsibleTrigger>
                    <CollapsibleContent>
                        <table class="tagdiff">
                            <tbody>
                                <tr
                                    v-for="row in rowsOf(file)"
                                    :key="row.tag"
                                    class="diff"
                                    :data-change="row.change"
                                    data-test="tag-row"
                                >
                                    <th scope="row">
                                        <template
                                            v-for="(part, index) in keyParts(row.tag)"
                                            :key="index"
                                            >{{ part }}<wbr
                                        /></template>
                                    </th>
                                    <template v-if="characters(row)">
                                        <td>
                                            <template
                                                v-for="(part, index) in characters(row)"
                                                :key="index"
                                            >
                                                <del v-if="part.kind === 'removed'">{{
                                                    part.text
                                                }}</del>
                                                <span v-else-if="part.kind === 'same'">{{
                                                    part.text
                                                }}</span>
                                            </template>
                                        </td>
                                        <td>
                                            <template
                                                v-for="(part, index) in characters(row)"
                                                :key="index"
                                            >
                                                <ins v-if="part.kind === 'added'">{{
                                                    part.text
                                                }}</ins>
                                                <span v-else-if="part.kind === 'same'">{{
                                                    part.text
                                                }}</span>
                                            </template>
                                        </td>
                                    </template>
                                    <template v-else>
                                        <td>
                                            <del v-if="row.before.length > 0">{{
                                                row.before.join('; ')
                                            }}</del>
                                        </td>
                                        <td>
                                            <ins v-if="row.after.length > 0">{{
                                                row.after.join('; ')
                                            }}</ins>
                                        </td>
                                    </template>
                                </tr>
                            </tbody>
                        </table>
                        <p
                            v-if="file.stripped.length > 0"
                            class="change-note"
                            data-test="stripped"
                        >
                            removed before import: {{ file.stripped.join(', ') }}
                        </p>
                        <p v-if="file.error" class="error">{{ file.error }}</p>
                    </CollapsibleContent>
                </CollapsibleRoot>
            </ol>
        </section>
        <section class="change-section library" data-test="diff-fields">
            <h3 class="change-title">
                Library fields
                <span class="scope-note">(beets only, not written to files)</span>
            </h3>
            <dl class="libfields">
                <div v-for="field in preview.fields" :key="field.field">
                    <dt>{{ field.field }}</dt>
                    <dd>{{ field.values.join('; ') }}</dd>
                </div>
            </dl>
        </section>
        <div class="change-grid">
            <section class="change-section" data-test="diff-images">
                <h3 class="change-title">Other files of the folder</h3>
                <p v-if="preview.images.kept_for" class="change-note">
                    The folder stays, because {{ preview.images.kept_for }} remains in it.
                </p>
                <ul class="plain-list">
                    <li
                        v-for="change in pathChanges"
                        :key="change.source"
                        class="path-change"
                        data-test="path-change"
                    >
                        <span class="sr-only">{{ change.verb }}</span>
                        <code class="diff" data-change="removed"
                            ><span aria-hidden="true">− </span>{{ change.source }}</code
                        >
                        <span class="sr-only">to</span>
                        <code class="diff" data-change="added"
                            ><span aria-hidden="true">+ </span
                            >{{ change.destination }}</code
                        >
                    </li>
                    <li
                        v-for="deleted in preview.images.deleted"
                        :key="deleted"
                        class="path-change"
                        data-change="removed"
                    >
                        <span class="sr-only">Deleted</span>
                        <code class="diff" data-change="removed"
                            ><span aria-hidden="true">− </span>{{ deleted }}</code
                        >
                    </li>
                </ul>
            </section>
            <section
                v-if="preview.replacement"
                class="change-section"
                data-test="diff-replacement"
            >
                <h3 class="change-title">Replaced album</h3>
                <p data-test="replaced-album">
                    Replaces {{ replacedName(preview.replacement) }} in
                    <code class="mono">{{ preview.replacement.folder }}</code>
                </p>
                <p v-if="preview.replacement.moved_to" class="change-note">
                    Its folder moves to
                    <code class="mono">{{ preview.replacement.moved_to }}</code>.
                </p>
                <p v-else class="change-note">Its folder stays in place.</p>
                <p v-if="!replace" class="change-note">
                    Replace is unchecked, so this release is not imported.
                </p>
            </section>
        </div>
    </div>
</template>
