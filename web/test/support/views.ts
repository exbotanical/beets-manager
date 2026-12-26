import type {
    CandidateView,
    ComponentView,
    FailureView,
    FolderDetail,
    FolderRow,
    JobDetail,
    JobSummary,
    PathSegmentView,
    PreviewView,
    QueueView,
    ReasonView,
    ReleaseView,
} from '../../src/api/generated/types.gen'

/** The failure of a check of which `path` has `count` damaged frames. */
export function damaged(path: string, count: number, others = 0): FailureView {
    return { kind: 'check', path, detail: { kind: 'damaged_frames', count }, others }
}

/** The reason of a plan that the failure of the component `name` stops. */
export function stopped(name: string, label: string, failure: FailureView): ReasonView {
    return {
        kind: 'not_accepted',
        stoppers: [{ name, label, outcome: 'fail', failure, blocked_by: null }],
    }
}

export function resolved(text: string): PathSegmentView {
    return { text, pending: false, waiting_on: [] }
}

export function pending(text: string, ...waitingOn: string[]): PathSegmentView {
    return { text, pending: true, waiting_on: waitingOn }
}

/** The preview of the ready release of `readyRelease`, with the fields a test sets. */
export function preview(fields: Partial<PreviewView> = {}): PreviewView {
    return {
        files: [
            {
                source: '01.flac',
                destination: [
                    resolved('Steve Reich'),
                    resolved('Drumming'),
                    resolved('01 Part I.flac'),
                ],
                tags: [
                    { tag: 'genres', before: [], after: ['Zeuhl'], change: 'added' },
                    {
                        tag: 'title',
                        before: ['Part 1'],
                        after: ['Part I'],
                        change: 'changed',
                    },
                ],
                raw_tags: [
                    { tag: 'GENRE', before: [], after: ['Zeuhl'], change: 'added' },
                    {
                        tag: 'TITLE',
                        before: ['Part 1'],
                        after: ['Part I'],
                        change: 'changed',
                    },
                ],
                stripped: ['ID3v1'],
                error: '',
            },
        ],
        fields: [
            { field: 'category', values: ['Jazz'] },
            { field: 'genres', values: ['Zeuhl'] },
        ],
        images: {
            renamed: [{ source: 'cover.png', destination: 'cover.jpg' }],
            moved: [{ source: 'back.png', destination: 'Steve Reich/Drumming/back.png' }],
            deleted: ['notes.txt'],
            kept_for: null,
        },
        replacement: {
            album: {
                artist: 'Steve Reich',
                album: 'Drumming',
                year: 1971,
                formats: ['FLAC'],
            },
            folder: '/music/Steve Reich/Drumming',
            moved_to: '/replaced/Steve Reich/Drumming',
            kept_in_place: false,
        },
        ...fields,
    }
}

/** A candidate release of MusicBrainz, with the fields that a test sets. */
export function candidate(fields: Partial<CandidateView> = {}): CandidateView {
    return {
        summary: 'Steve Reich - Drumming (1974), 4 tracks',
        similarity: 0.95,
        source: 'MusicBrainz',
        release_id: 'rel-drumming',
        ...fields,
    }
}

/** A ready release of a job, with the fields that a test sets. */
export function readyRelease(id = 'a', fields: Partial<ReleaseView> = {}): ReleaseView {
    return {
        id,
        name: 'Steve Reich - Drumming',
        not_utf8: false,
        raw_name: null,
        path: '/downloads/Steve Reich - Drumming',
        section: 'ready',
        reason: null,
        components: [],
        match: candidate(),
        match_state: 'matched',
        others: [],
        category: null,
        genres: [],
        destination: [resolved('Steve Reich'), resolved('Drumming')],
        choice: { category: 'Jazz', genres: ['Zeuhl'], replace: false },
        preview: preview(),
        ...fields,
    }
}

/** The job `job-${id}` of `release` as the queue lists it, in the state of its section. */
export function jobSummary(
    release: ReleaseView,
    fields: Partial<JobSummary> = {},
): JobSummary {
    return {
        id: `job-${release.id}`,
        folder: release.id,
        name: release.name,
        not_utf8: release.not_utf8,
        raw_name: release.raw_name,
        state: release.section === 'planning' ? 'queued' : release.section,
        place: null,
        done: 0,
        total: 0,
        reason: null,
        revision: 1,
        section: release.section,
        release_reason: release.reason,
        match: release.match,
        destination: release.destination,
        replacement:
            release.choice?.replace === true
                ? (release.preview?.replacement ?? null)
                : null,
        shared_with: [],
        ...fields,
    }
}

/** The detail of the job `job-${id}` of `release`, at revision 1. */
export function jobDetail(
    release: ReleaseView,
    fields: Partial<JobDetail> = {},
): JobDetail {
    return { id: `job-${release.id}`, revision: 1, release, ...fields }
}

/** The queue, empty by default, with the fields that a test sets. */
export function queueView(fields: Partial<QueueView> = {}): QueueView {
    return {
        version: 1,
        jobs: [],
        sources: 'FakeSource',
        manual: false,
        genre_options: [],
        category_options: [],
        added_genres: [],
        undo: null,
        ...fields,
    }
}

/** The detail of a pending folder with one audio file, with the fields that a test sets. */
export function folderDetail(
    id: string,
    fields: Partial<FolderDetail> = {},
): FolderDetail {
    return {
        id,
        name: `Release ${id}`,
        not_utf8: false,
        raw_name: null,
        path: `/downloads/Release ${id}`,
        state: 'pending',
        reason: null,
        files: [{ path: '01.flac', size: 2500, kind: 'audio' }],
        discs: [],
        total_bytes: 2500,
        cached: false,
        components: [],
        match: null,
        ...fields,
    }
}

/** A row of the folder list, pending by default, with the fields that a test sets. */
export function folderRow(id: string, fields: Partial<FolderRow> = {}): FolderRow {
    return {
        id,
        name: `Release ${id}`,
        not_utf8: false,
        raw_name: null,
        state: 'pending',
        reason: null,
        ...fields,
    }
}

/** A component that passes and takes the override `control`, with the fields a test sets. */
export function component(
    name: string,
    control: ComponentView['control'],
    fields: Partial<ComponentView> = {},
): ComponentView {
    return {
        name,
        label: `Label of ${name}`,
        outcome: 'pass',
        failure: null,
        blocked_by: null,
        findings: [],
        control,
        suggestion: null,
        overridden: false,
        justification: '',
        ...fields,
    }
}
