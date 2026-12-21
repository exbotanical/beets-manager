import { describe, expect, it } from 'vitest'

import {
    optionLabel,
    sectionLabel,
    settingLabel,
} from '../../../src/components/settings/labels'

describe('settingLabel', () => {
    it.each([
        ['port', 'Port'],
        ['config_dir', 'Config directory'],
        ['musicbrainz_search_limit', 'MusicBrainz search limit'],
        ['min_sample_rate_hz', 'Min sample rate (Hz)'],
        ['audible_dbfs', 'Audible (dBFS)'],
        ['heartbeat_seconds', 'Heartbeat (seconds)'],
        ['io_class', 'I/O class'],
        ['hz', 'Hz'],
    ])('labels %s as %s', (key, label) => {
        expect(settingLabel(key)).toBe(label)
    })
})

describe('sectionLabel', () => {
    it.each([
        ['share.targets', 'targets', 'Share targets'],
        ['share.targets.soulseek.device', 'device', 'Device'],
    ])('labels the table %s as %s', (key, name, label) => {
        expect(sectionLabel(key, name)).toBe(label)
    })
})

describe('optionLabel', () => {
    it.each([
        ['web.theme', 'liner_notes', 'Liner notes'],
        ['web.appearance', 'system_default', 'System default'],
        ['resources.io_class', 'best-effort', 'Best effort'],
        ['logging.level', 'WARNING', 'Warning'],
        ['share.targets.*.links', 'hardlink', 'Hard link'],
        ['web.theme', 'unlabelled', 'unlabelled'],
    ])('labels %s = %s as %s', (key, option, label) => {
        expect(optionLabel(key, option)).toBe(label)
    })
})
