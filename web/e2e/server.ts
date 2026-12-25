import { spawn } from 'node:child_process'
import { once } from 'node:events'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

import type { APIRequestContext } from '@playwright/test'
import type { ChildProcess } from 'node:child_process'

/** A phase at whose first file a run of the server waits while its gate is closed. */
export type GatePhase =
    'checking' | 'hashing' | 'looking up releases' | 'scanning for malware'

/** A server of the built pages on a new fixture environment: tests/interfaces/web/e2e.py. */
export interface E2eServer {
    readonly origin: string
    readonly configFile: string
    url: (path: string) => string
    setGate: (phase: GatePhase, closed: boolean) => Promise<void>
    // Adds an album without files to the library, as another import would; returns its ID.
    addAlbum: (albumartist: string, album: string, year: number) => Promise<number>
    // Stops the server, which deletes its environment; returns its standard error.
    stop: () => Promise<string>
}

interface Ready {
    origin: string
    config: string
}

const ROOT = fileURLToPath(new URL('../..', import.meta.url))
const STATIC = path.join(ROOT, 'src', 'beets_manager', 'interfaces', 'web', 'static')

/**
 * Starts a server with each line of `config` in its config.toml, and returns it once
 * it listens. `spawned` receives the server's stop as soon as the process exists.
 */
export async function startServer(
    config: readonly string[],
    request: APIRequestContext,
    spawned: (stop: () => Promise<string>) => void,
): Promise<E2eServer> {
    const child = spawn(
        'uv',
        [
            'run',
            '--frozen',
            'python',
            '-m',
            'tests.interfaces.web.e2e',
            STATIC,
            ...config,
        ],
        { cwd: ROOT, detached: true, stdio: ['ignore', 'pipe', 'pipe'] },
    )
    const errors: string[] = []
    child.stderr?.setEncoding('utf8')
    child.stderr?.on('data', (chunk: string) => errors.push(chunk))
    const stop = async (): Promise<string> => {
        await stopGroup(child)
        return errors.join('')
    }
    spawned(stop)
    const ready = await readiness(child, () => errors.join(''))
    const { origin } = ready
    return {
        origin,
        configFile: ready.config,
        url: route => `${origin}${route}`,
        setGate: async (phase, closed) => {
            const response = await request.put(`${origin}/e2e/gates`, {
                data: { phase, closed },
                headers: { origin },
            })
            if (!response.ok()) {
                throw new Error(
                    `the gate of ${phase} answered ${String(response.status())}`,
                )
            }
        },
        addAlbum: async (albumartist, album, year) => {
            const response = await request.post(`${origin}/e2e/albums`, {
                data: { albumartist, album, year },
                headers: { origin },
            })
            const albumId: unknown = await response.json()
            if (!response.ok() || typeof albumId !== 'number') {
                throw new Error(`adding ${album} answered ${String(response.status())}`)
            }
            return albumId
        },
        stop,
    }
}

async function readiness(child: ChildProcess, log: () => string): Promise<Ready> {
    const { stdout } = child
    if (stdout === null) {
        throw new Error('the server has no standard output')
    }
    const line = await new Promise<string>((resolve, reject) => {
        createInterface({ input: stdout }).once('line', resolve)
        child.once('error', reject)
        child.once('exit', code => {
            reject(new Error(`the server exited with ${String(code)}:\n${log()}`))
        })
    })
    const value: unknown = JSON.parse(line)
    if (!isReady(value)) {
        throw new Error(`the server wrote ${line}`)
    }
    return value
}

function isReady(value: unknown): value is Ready {
    return (
        typeof value === 'object' &&
        value !== null &&
        'origin' in value &&
        typeof value.origin === 'string' &&
        'config' in value &&
        typeof value.config === 'string'
    )
}

// Signals the process group, which has uv and the Python process it starts.
async function stopGroup(child: ChildProcess): Promise<void> {
    if (child.exitCode !== null || child.signalCode !== null) {
        return
    }
    const { pid } = child
    if (pid === undefined) {
        throw new Error('the server has no process ID')
    }
    const exited = once(child, 'exit')
    try {
        process.kill(-pid, 'SIGTERM')
    } catch (error) {
        // The group ended after the check, and Node reports its exit later.
        if (!isNoSuchProcess(error)) {
            throw error
        }
    }
    await exited
}

function isNoSuchProcess(error: unknown): boolean {
    return error instanceof Error && 'code' in error && error.code === 'ESRCH'
}
