<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import { postSubmit } from '../api/generated/sdk.gen'
import NameLabel from '../components/common/NameLabel.vue'
import { useRunStore } from '../stores/run'

import type { ComponentView, ReleaseView } from '../api/generated/types.gen'

const store = useRunStore()
const router = useRouter()

const ready = computed(() =>
    (store.view?.releases ?? []).filter(release => release.section === 'ready'),
)
const included = computed(() => ready.value.filter(release => release.choice?.include))
const skipped = computed(() =>
    ready.value.filter(release => release.choice?.include === false),
)

function overrides(release: ReleaseView): ComponentView[] {
    return release.components.filter(component => component.overridden)
}

async function submit(): Promise<void> {
    await postSubmit({ body: {}, throwOnError: true })
    await router.push('/')
}
</script>

<template>
    <section class="panel">
        <div class="panel-head">
            <h1 class="panel-title">Review</h1>
            <p v-if="store.view" class="panel-meta">
                {{ included.length }} to import, {{ skipped.length }} skipped
            </p>
        </div>
        <div class="panel-body">
            <p v-if="!store.view" class="review-empty" aria-busy="true">
                <span class="skeleton" />
            </p>
            <p v-else-if="included.length === 0" class="review-empty">
                No release is ready to import.
            </p>
            <ul v-else class="review-list">
                <li
                    v-for="release in included"
                    :key="release.id"
                    class="review-item"
                    :data-test="`review-${release.id}`"
                >
                    <h2 class="review-title">
                        <NameLabel
                            :name="release.name"
                            :not-utf8="release.not_utf8"
                            :raw-name="release.raw_name"
                        />
                    </h2>
                    <dl v-if="release.choice" class="facts review-facts">
                        <div class="fact">
                            <dt>Category</dt>
                            <dd>{{ release.choice.category || 'None' }}</dd>
                        </div>
                        <div class="fact">
                            <dt>Genres</dt>
                            <dd>{{ release.choice.genres.join(', ') || 'None' }}</dd>
                        </div>
                        <div v-if="release.preview?.replacement" class="fact fact-wide">
                            <dt>
                                {{
                                    release.choice.replace
                                        ? 'Replaces'
                                        : 'Does not replace'
                                }}
                            </dt>
                            <dd>{{ release.preview.replacement.album }}</dd>
                        </div>
                        <div v-if="overrides(release).length > 0" class="fact fact-wide">
                            <dt>Overrides</dt>
                            <dd>
                                <ul class="plain-list">
                                    <li
                                        v-for="component in overrides(release)"
                                        :key="component.name"
                                    >
                                        <code>{{ component.name }}</code>
                                        <span v-if="component.justification">{{
                                            component.justification
                                        }}</span>
                                    </li>
                                </ul>
                            </dd>
                        </div>
                    </dl>
                </li>
            </ul>
            <template v-if="skipped.length > 0">
                <h2 class="change-title review-skipped-title">Skipped in the review</h2>
                <ul class="plain-list" data-test="skipped">
                    <li v-for="release in skipped" :key="release.id">
                        {{ release.name }}
                    </li>
                </ul>
            </template>
            <div class="form-actions">
                <button type="button" class="btn btn-primary" @click="submit">
                    Submit
                </button>
                <button type="button" class="btn" @click="router.push('/')">Back</button>
            </div>
        </div>
    </section>
</template>
