import { useQuery } from '@pinia/colada'

import { getSettings } from '../api/generated/sdk.gen'

import type { TomlValue } from '../api/generated/types.gen'

/** The form of one setting, as the Settings view renders it, read from the JSON schema. */
export type SchemaNode =
    | { kind: 'boolean' }
    | { kind: 'enum'; options: string[] }
    | { kind: 'list'; numbers: boolean }
    | { kind: 'listOrPath' }
    | { kind: 'map'; value: SchemaNode }
    | { kind: 'nullable'; inner: SchemaNode }
    | { kind: 'number'; integer: boolean }
    | {
          kind: 'object'
          properties: [string, SchemaNode][]
          // The first paragraph of each property's description, by key.
          descriptions: Readonly<Record<string, string>>
      }
    | { kind: 'string' }
    | { kind: 'unknown' }

type Json = Record<string, unknown>

export function useSettings() {
    return useQuery({
        key: ['settings'],
        query: async () => (await getSettings({ throwOnError: true })).data,
    })
}

export function isRecord(value: unknown): value is Json {
    return typeof value === 'object' && value !== null && !Array.isArray(value)
}

/** Returns the form of the schema `value`, resolving each `$ref` into `defs`. */
export function schemaNode(value: unknown, defs: Json): SchemaNode {
    const schema = resolved(value, defs)
    if (!schema) {
        return { kind: 'unknown' }
    }
    const { anyOf } = schema
    if (Array.isArray(anyOf)) {
        return unionNode(
            anyOf.map((option: unknown) => resolved(option, defs) ?? {}),
            defs,
        )
    }
    const { enum: options, type } = schema
    if (Array.isArray(options)) {
        return { kind: 'enum', options: options.map(String) }
    }
    switch (type) {
        case 'boolean': {
            return { kind: 'boolean' }
        }
        case 'integer':
        case 'number': {
            return { kind: 'number', integer: type === 'integer' }
        }
        case 'string': {
            return { kind: 'string' }
        }
        case 'array': {
            return { kind: 'list', numbers: isNumberSchema(resolved(schema.items, defs)) }
        }
        case 'object': {
            return objectNode(schema, defs)
        }
        default: {
            return { kind: 'unknown' }
        }
    }
}

/** Returns the key of an edit's path in a map of edits. */
export function editKey(path: readonly string[]): string {
    return path.join('\u0000')
}

/** Returns the value at `key` of a table, or undefined when `value` is no table. */
export function childOf(
    value: TomlValue | undefined,
    key: string,
): TomlValue | undefined {
    return isRecord(value) && isTomlValue(value[key]) ? value[key] : undefined
}

export function isTomlValue(value: unknown): value is TomlValue {
    if (['boolean', 'number', 'string'].includes(typeof value)) {
        return true
    }
    if (Array.isArray(value)) {
        return value.every((item: unknown) => isTomlValue(item))
    }
    return isRecord(value) && Object.values(value).every(item => isTomlValue(item))
}

function resolved(value: unknown, defs: Json): Json | null {
    if (!isRecord(value)) {
        return null
    }
    const { $ref: reference } = value
    if (typeof reference !== 'string') {
        return value
    }
    const target = defs[reference.replace('#/$defs/', '')]
    return isRecord(target) ? resolved(target, defs) : null
}

function unionNode(options: Json[], defs: Json): SchemaNode {
    const others = options.filter(option => option.type !== 'null')
    const [only] = others
    if (others.length < options.length && others.length === 1 && only) {
        return { kind: 'nullable', inner: schemaNode(only, defs) }
    }
    const types = new Set(others.map(option => option.type))
    return types.size === 2 && types.has('array') && types.has('string')
        ? { kind: 'listOrPath' }
        : { kind: 'unknown' }
}

function objectNode(schema: Json, defs: Json): SchemaNode {
    const { properties, additionalProperties } = schema
    if (isRecord(properties)) {
        const entries = Object.entries(properties)
        return {
            kind: 'object',
            properties: entries.map(([name, property]) => [
                name,
                schemaNode(property, defs),
            ]),
            descriptions: Object.fromEntries(
                entries.map(([name, property]) => [name, descriptionOf(property, defs)]),
            ),
        }
    }
    return isRecord(additionalProperties)
        ? { kind: 'map', value: schemaNode(additionalProperties, defs) }
        : { kind: 'unknown' }
}

// Returns the summary of a property's own description, or else of its model's.
function descriptionOf(property: unknown, defs: Json): string {
    const schema = isRecord(property) ? property : {}
    const { anyOf } = schema
    const options = Array.isArray(anyOf) ? anyOf : []
    const described = [
        schema,
        resolved(schema, defs),
        ...options.map((option: unknown) => resolved(option, defs)),
    ].find(candidate => typeof candidate?.description === 'string')
    return summary(described?.description)
}

// Returns the first paragraph of a schema description, on one line.
function summary(description: unknown): string {
    const [first = ''] = typeof description === 'string' ? description.split('\n\n') : []
    return first.replaceAll(/\s+/g, ' ').trim()
}

function isNumberSchema(schema: Json | null): boolean {
    return schema?.type === 'integer' || schema?.type === 'number'
}
