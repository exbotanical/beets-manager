<script setup lang="ts">
import IconButton from '../common/IconButton.vue'

// The buttons of a detail that step to the previous and the next row, and close it.
const emit = defineEmits<{ previous: []; next: []; close: [] }>()
</script>

<template>
    <div class="detail-nav">
        <IconButton
            test="previous"
            icon="up"
            label="Previous row"
            shortcut="k"
            :keys="['k']"
            quiet
            @act="emit('previous')"
        />
        <IconButton
            test="next"
            icon="chevron"
            label="Next row"
            shortcut="j"
            :keys="['j']"
            quiet
            @act="emit('next')"
        />
        <IconButton
            test="close"
            icon="close"
            label="Close detail"
            shortcut="Escape"
            :keys="['Esc']"
            quiet
            @act="emit('close')"
        />
    </div>
</template>
