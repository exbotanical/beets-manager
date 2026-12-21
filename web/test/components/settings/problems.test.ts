import { describe, expect, it } from 'vitest'

import {
    ownProblems,
    problemsWithin,
    problemText,
    refusedProblems,
} from '../../../src/components/settings/problems'

import type { SettingProblemView } from '../../../src/api/generated/types.gen'

const LIMIT: SettingProblemView = {
    path: ['lookup', 'musicbrainz_search_limit'],
    message: 'Input should be greater than or equal to 1',
}
const IGNORED: SettingProblemView = {
    path: ['paths', 'ignore', 1],
    message: 'Value error, a path without glob characters must be absolute',
}
const TARGET: SettingProblemView = {
    path: ['share', 'targets', 'bad name', '[key]'],
    message: 'String should match pattern',
}
const PROBLEMS = [LIMIT, IGNORED, TARGET]

describe('refusedProblems', () => {
    it.each([
        ['a refusal', { detail: 'x', problems: [LIMIT, IGNORED] }, [LIMIT, IGNORED]],
        ['a refusal without problems', { detail: 'x', problems: [] }, []],
        ['a request validation error', { detail: [{ loc: ['body'], msg: 'x' }] }, []],
        ['a malformed problem', { problems: [{ path: [{}], message: 'x' }] }, []],
        ['text', 'Internal Server Error', []],
        ['null', null, []],
    ])('reads %s', (_name, body, problems) => {
        expect(refusedProblems(body)).toEqual(problems)
    })
})

describe('problemsWithin', () => {
    it.each([
        [['lookup'], [LIMIT]],
        [['lookup', 'musicbrainz_search_limit'], [LIMIT]],
        [['lookup', 'discogs_search_limit'], []],
        [['paths', 'ignore'], [IGNORED]],
        [['share', 'targets', 'bad name'], [TARGET]],
        [['web'], []],
    ])('finds the problems within %j', (path, problems) => {
        expect(problemsWithin(PROBLEMS, path)).toEqual(problems)
    })
})

describe('ownProblems', () => {
    it.each([
        ['a shown key', ['lookup'], ['musicbrainz_search_limit'], []],
        ['an unshown key', ['lookup'], ['discogs_search_limit'], [LIMIT]],
        ['the table itself', ['lookup', 'musicbrainz_search_limit'], [], [LIMIT]],
        ['an unshown entry', ['share', 'targets'], ['soulseek'], [TARGET]],
    ])('keeps the problem of %s', (_name, path, shown, problems) => {
        expect(ownProblems(PROBLEMS, path, shown)).toEqual(problems)
    })
})

describe('problemText', () => {
    it.each([
        [LIMIT, ['lookup', 'musicbrainz_search_limit'], LIMIT.message],
        [IGNORED, ['paths', 'ignore'], `1: ${IGNORED.message}`],
        [TARGET, ['share', 'targets'], `bad name.[key]: ${TARGET.message}`],
    ])('words the problem at %j below %j', (problem, path, text) => {
        expect(problemText(problem, path)).toBe(text)
    })
})
