import { plainText } from '../common/parts'
import { shortReason } from '../table/descriptions'

import { detailParts, failureParts } from './outcomes'

import type { ComponentView, FindingView } from '../../api/generated/types.gen'
import type { Part } from '../common/parts'

/** How a component reads in the checks list. */
export type CheckStatus = 'blocked' | 'fail' | 'not_run' | 'overridden' | 'pass' | 'warn'

/**
 * A row of the checks list: a component, its status, its one-line detail, and the
 * label of the component that blocks it.
 */
export interface CheckRow {
    component: ComponentView
    status: CheckStatus
    detail: Part[]
    blocker: null | string
}

/** The rows that need attention, failures first, and the rows that pass. */
export interface CheckGroups {
    attention: CheckRow[]
    passed: CheckRow[]
}

export const STATUS_LABELS: Readonly<Record<CheckStatus, string>> = {
    fail: 'Failed',
    overridden: 'Overridden',
    warn: 'Warning',
    blocked: 'Blocked',
    not_run: 'Not run',
    pass: 'Passed',
}

export const SEVERITY_LABELS: Readonly<Record<FindingView['severity'], string>> = {
    failure: 'fail',
    warning: 'warning',
    info: 'info',
    overridden: 'overridden',
}

const ORDER: readonly CheckStatus[] = [
    'fail',
    'overridden',
    'warn',
    'blocked',
    'not_run',
    'pass',
]

// The explanation of each status, from the row and its component's reason.
const DESCRIPTIONS: Readonly<
    Record<CheckStatus, (row: CheckRow, reason: string) => string>
> = {
    fail: (row, reason) =>
        row.component.control === 'none'
            ? `The check failed: ${reason}. No override accepts it.`
            : `The check failed: ${reason}. An override accepts it.`,
    overridden: (_row, reason) => `The check failed: ${reason}. The override accepts it.`,
    warn: row => `The check passed with warnings: ${shortReason(plainText(row.detail))}.`,
    blocked: row =>
        `The check did not run, because ${row.blocker ?? 'a check'} did not pass.`,
    not_run: () => 'The check has no result that fits the release as it is now.',
    pass: () => 'The check passed.',
}

/** Returns one or two sentences that explain a check row's status. */
export function statusDescription(row: CheckRow): string {
    return DESCRIPTIONS[row.status](row, shortReason(plainText(row.detail)))
}

/** Returns the release's components as check rows, in status order, then plan order. */
export function checkGroups(components: ComponentView[]): CheckGroups {
    const labels = new Map(components.map(component => [component.name, component.label]))
    const unordered = components.map(component => checkRow(component, labels))
    const rows = ORDER.flatMap(status => unordered.filter(row => row.status === status))
    return {
        attention: rows.filter(row => row.status !== 'pass'),
        passed: rows.filter(row => row.status === 'pass'),
    }
}

/** Returns the count of each status that the rows have, in status order. */
export function statusCounts(groups: CheckGroups): [CheckStatus, number][] {
    const counts = new Map<CheckStatus, number>()
    for (const row of [...groups.attention, ...groups.passed]) {
        counts.set(row.status, (counts.get(row.status) ?? 0) + 1)
    }
    return [...counts]
}

function checkRow(
    component: ComponentView,
    labels: ReadonlyMap<string, string>,
): CheckRow {
    const warnings = component.findings.filter(finding => finding.severity === 'warning')
    const status = statusOf(component, warnings.length > 0)
    const { blocked_by: blockedBy } = component
    const blocker = blockedBy === null ? null : (labels.get(blockedBy) ?? blockedBy)
    return {
        component,
        status,
        detail: detailOf(component, status, warnings, blocker),
        blocker,
    }
}

function statusOf(component: ComponentView, warned: boolean): CheckStatus {
    if (component.outcome === 'fail') {
        return component.overridden ? 'overridden' : 'fail'
    }
    if (component.outcome === 'pass') {
        return warned ? 'warn' : 'pass'
    }
    return component.outcome
}

function detailOf(
    component: ComponentView,
    status: CheckStatus,
    warnings: FindingView[],
    blocker: null | string,
): Part[] {
    const [only] = warnings
    if (status === 'warn') {
        return warnings.length === 1 && only
            ? [
                  ...detailParts(only.detail),
                  { kind: 'text', text: ' in ' },
                  { kind: 'code', text: only.path },
              ]
            : [{ kind: 'text', text: `${String(warnings.length)} warnings` }]
    }
    if (status === 'blocked') {
        return [{ kind: 'text', text: `${blocker ?? 'a check'} did not pass` }]
    }
    if (status === 'not_run') {
        return [{ kind: 'text', text: 'no result fits the release as it is now' }]
    }
    return component.failure === null ? [] : failureParts(component.failure)
}
