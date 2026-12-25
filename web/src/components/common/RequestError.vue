<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'

import AppIcon from './AppIcon.vue'

import type { ApiError } from '../../api/client'

// The error of a request: its message, and, when the state of some jobs refused it,
// their releases' names behind a disclosure.
defineProps<{ error: ApiError }>()
</script>

<template>
    <div class="request-error" role="alert" data-test="request-error">
        <p class="error">{{ error.message }}.</p>
        <CollapsibleRoot v-if="error.refusal" class="names">
            <CollapsibleTrigger class="check-summary" data-test="refused-names"
                ><span class="group-chevron"><AppIcon name="chevron" /></span>Show the
                releases</CollapsibleTrigger
            >
            <CollapsibleContent>
                <ul class="plain-list names-list">
                    <li v-for="name in error.refusal.names" :key="name">{{ name }}</li>
                </ul>
            </CollapsibleContent>
        </CollapsibleRoot>
    </div>
</template>
