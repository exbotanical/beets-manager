<script setup lang="ts">
import { computed } from 'vue'

import CopyButton from '../common/CopyButton.vue'
import IconButton from '../common/IconButton.vue'

import type { CandidateView } from '../../api/generated/types.gen'

// A candidate release: its similarity, summary, source, and ID, which copies. A
// `usable` candidate offers to match the release against it.
const props = withDefaults(
    defineProps<{ candidate: CandidateView; usable?: boolean }>(),
    {
        usable: false,
    },
)
const emit = defineEmits<{ use: [releaseId: string] }>()

const percent = computed(() => `${(props.candidate.similarity * 100).toFixed(1)}%`)
</script>

<template>
    <span class="candidate" data-test="candidate">
        <span class="candidate-text"
            ><span class="num">{{ percent }}</span> {{ candidate.summary }},
            {{ candidate.source }}
            <code class="release-id" data-test="release-id">{{
                candidate.release_id
            }}</code></span
        >
        <CopyButton
            :text="candidate.release_id"
            :label="`Copy the ${candidate.source} release ID`"
        />
        <IconButton
            v-if="usable"
            test="use-candidate"
            icon="use"
            label="Use this release"
            quiet
            @act="emit('use', candidate.release_id)"
        />
    </span>
</template>
