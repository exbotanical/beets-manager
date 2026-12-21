import { shortReason } from '../table/descriptions'

import type { ComponentView, FindingView } from '../../api/generated/types.gen'

/** How a component reads in the checks list. */
export type CheckStatus = 'blocked' | 'fail' | 'not_run' | 'overridden' | 'pass' | 'warn'

/** A row of the checks list: a component, its status, and its one-line detail. */
export interface CheckRow {
    component: ComponentView
    status: CheckStatus
    detail: string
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
    warn: row => `The check passed with warnings: ${shortReason(row.detail)}.`,
    blocked: row =>
        `The check did not run, because ${row.component.detail} did not pass.`,
    not_run: () => 'The check has no result that fits the release as it is now.',
    pass: () => 'The check passed.',
}

/** Returns one or two sentences that explain a check row's status. */
export function statusDescription(row: CheckRow): string {
    return DESCRIPTIONS[row.status](row, shortReason(row.component.detail))
}

/** Returns the release's components as check rows, in status order, then plan order. */
export function checkGroups(components: ComponentView[]): CheckGroups {
    const unordered = components.map(component => checkRow(component))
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

function checkRow(component: ComponentView): CheckRow {
    const warnings = component.findings.filter(finding => finding.severity === 'warning')
    const status = statusOf(component, warnings.length > 0)
    return { component, status, detail: detailOf(component, status, warnings) }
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
): string {
    const [only] = warnings
    if (status === 'warn') {
        return warnings.length === 1 && only
            ? `${only.path}: ${only.detail}`
            : `${String(warnings.length)} warnings`
    }
    if (status === 'blocked') {
        return `${component.detail} did not pass`
    }
    return status === 'not_run'
        ? 'no result fits the release as it is now'
        : component.detail
}
