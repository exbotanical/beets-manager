import { describe, expect, it } from 'vitest'

import { schemaNode } from '../../src/queries/settings'

const DEFS = {
    Device: {
        type: 'object',
        description: 'The Android device.\n\nIt receives a copy of the share root.',
        properties: { model: { type: 'string' } },
    },
    Web: { type: 'object', properties: { port: { type: 'integer' } } },
}

describe('schemaNode', () => {
    it('describes each property by its own description, or else by its model', () => {
        const node = schemaNode(
            {
                type: 'object',
                properties: {
                    web: { $ref: '#/$defs/Web', description: 'The web app.' },
                    device: { anyOf: [{ $ref: '#/$defs/Device' }, { type: 'null' }] },
                    port: { type: 'integer', description: 'The\n  port.' },
                    plain: { type: 'string' },
                },
            },
            DEFS,
        )
        expect(node.kind === 'object' ? node.descriptions : null).toEqual({
            web: 'The web app.',
            device: 'The Android device.',
            port: 'The port.',
            plain: '',
        })
    })
})
