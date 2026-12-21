import { isRecord } from '../../queries/settings'

import type { SettingProblemView } from '../../api/generated/types.gen'

/** Returns the problems of a refused save's body, or none when it lists none. */
export function refusedProblems(body: unknown): SettingProblemView[] {
    return isRecord(body) && Array.isArray(body.problems)
        ? body.problems.filter((item: unknown) => isProblem(item))
        : []
}

/** Returns the problems at `path` or within it. */
export function problemsWithin(
    problems: readonly SettingProblemView[],
    path: readonly string[],
): SettingProblemView[] {
    return problems.filter(problem =>
        path.every((key, index) => String(problem.path[index]) === key),
    )
}

/** Returns the problems within the table at `path` that none of its `shown` keys shows. */
export function ownProblems(
    problems: readonly SettingProblemView[],
    path: readonly string[],
    shown: readonly string[],
): SettingProblemView[] {
    return problemsWithin(problems, path).filter(problem => {
        const key = problem.path[path.length]
        return key === undefined || !shown.includes(String(key))
    })
}

/** Returns a problem's message, after the part of its path below `path`. */
export function problemText(
    problem: SettingProblemView,
    path: readonly string[],
): string {
    const below = problem.path.slice(path.length).map(String)
    return below.length > 0 ? `${below.join('.')}: ${problem.message}` : problem.message
}

function isProblem(item: unknown): item is SettingProblemView {
    return (
        isRecord(item) &&
        typeof item.message === 'string' &&
        Array.isArray(item.path) &&
        item.path.every(
            (part: unknown) => typeof part === 'string' || typeof part === 'number',
        )
    )
}
