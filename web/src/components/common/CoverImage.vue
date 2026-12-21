<script setup lang="ts">
import { ref, watch } from 'vue'

import { coverUrl } from '../../api/covers'

const props = defineProps<{ release: string; size: 'detail' | 'row' }>()

const state = ref<'loaded' | 'loading' | 'missing'>('loading')
watch(
    () => props.release,
    () => {
        state.value = 'loading'
    },
)
</script>

<template>
    <span
        class="cover"
        :class="{ 'cover-lg': size === 'detail', 'cover-empty': state === 'missing' }"
        :data-state="state"
        aria-hidden="true"
    >
        <img
            v-if="state !== 'missing'"
            :src="coverUrl(release)"
            alt=""
            :loading="size === 'row' ? 'lazy' : 'eager'"
            decoding="async"
            @load="state = 'loaded'"
            @error="state = 'missing'"
        />
    </span>
</template>
